#!/usr/bin/env python3
"""Cross-database deduplication and auditable shortlist generation.

The script never writes screening decisions. It merges only strong duplicate
signals and emits weaker similarities for researcher review.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path
from typing import Iterable


SOURCE_ORDER = {
    "ACM Digital Library": 0,
    "IEEE Xplore": 1,
    "ScienceDirect": 2,
    "CyberLeninka": 3,
    "arXiv": 4,
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "based", "by", "for", "from",
    "in", "into", "of", "on", "the", "to", "towards", "using", "via", "with",
    "analysis", "approach", "framework", "method", "model", "models", "system",
    "systems", "study",
}

CLUSTER_FIELDS = [
    "cluster_id", "canonical_title", "canonical_authors", "canonical_year",
    "canonical_doi", "canonical_url", "canonical_abstract", "source_databases",
    "query_ids", "query_families", "mapped_rq", "record_count", "match_methods",
    "duplicate_paper_ids", "original_final_decisions", "relevance_score",
    "screening_bucket", "suggested_rq", "score_rationale",
]

RECORD_MAP_FIELDS = [
    "cluster_id", "source_database", "source_row", "title", "authors", "year",
    "doi", "url", "query_ids", "query_families", "mapped_rq",
    "duplicate_paper_id", "cluster_match_methods",
]

AMBIGUOUS_FIELDS = [
    "left_source", "left_title", "left_url", "right_source", "right_title",
    "right_url", "title_similarity", "token_jaccard", "author_compatible",
    "year_compatible", "action",
]

SHORTLIST_FIELDS = [
    "shortlist_rank", "shortlist_tier", "cluster_id", "title", "authors", "year",
    "doi", "url", "source_databases", "query_families", "mapped_rq", "suggested_rq",
    "primary_rq",
    "relevance_score", "score_rationale", "why_review", "review_decision",
    "exclusion_reason", "reviewer_notes",
]


class UnionFind:
    def __init__(self, size: int) -> None:
        self.parent = list(range(size))
        self.rank = [0] * size

    def find(self, value: int) -> int:
        while self.parent[value] != value:
            self.parent[value] = self.parent[self.parent[value]]
            value = self.parent[value]
        return value

    def union(self, left: int, right: int) -> bool:
        left_root, right_root = self.find(left), self.find(right)
        if left_root == right_root:
            return False
        if self.rank[left_root] < self.rank[right_root]:
            left_root, right_root = right_root, left_root
        self.parent[right_root] = left_root
        if self.rank[left_root] == self.rank[right_root]:
            self.rank[left_root] += 1
        return True


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalize_doi(value: object) -> str:
    normalized = clean(value).casefold()
    normalized = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", normalized)
    return normalized.rstrip(".,; ")


def normalize_title(value: object) -> str:
    normalized = unicodedata.normalize("NFKD", clean(value)).casefold()
    return re.sub(r"[^\w]+", "", normalized)


def stable_cluster_id(row: dict[str, str]) -> str:
    identity = normalize_doi(row.get("doi", ""))
    if not identity:
        identity = normalize_title(row.get("title", ""))
    digest = hashlib.sha1(identity.encode("utf-8")).hexdigest()[:12].upper()
    return f"XDB-{digest}"


def title_words(value: object) -> list[str]:
    normalized = unicodedata.normalize("NFKD", clean(value)).casefold()
    words = re.findall(r"[\w]+", normalized)
    return [word for word in words if word not in STOPWORDS and len(word) > 2]


def split_multi(value: object) -> list[str]:
    return [part.strip() for part in re.split(r"[;|]", clean(value)) if part.strip()]


def ordered_unique(values: Iterable[str], *, sort: bool = True) -> str:
    unique = list(dict.fromkeys(value for value in values if value))
    if sort:
        unique.sort(key=str.casefold)
    return ";".join(unique)


def ordered_sources(values: Iterable[str]) -> str:
    unique = list(dict.fromkeys(value for value in values if value))
    unique.sort(key=lambda value: (SOURCE_ORDER.get(value, 99), value.casefold()))
    return ";".join(unique)


def first_author_surname(value: object) -> str:
    author = split_multi(value)[0] if split_multi(value) else ""
    tokens = re.findall(r"[\w'-]+", unicodedata.normalize("NFKD", author).casefold())
    tokens = [token for token in tokens if len(token) > 1]
    return tokens[-1] if tokens else ""


def years_compatible(left: object, right: object) -> bool:
    try:
        return abs(int(clean(left)) - int(clean(right))) <= 1
    except ValueError:
        return True


def authors_compatible(left: object, right: object) -> bool:
    left_surname = first_author_surname(left)
    right_surname = first_author_surname(right)
    return bool(left_surname and right_surname and left_surname == right_surname)


def title_similarity(left: object, right: object) -> tuple[float, float]:
    left_text = " ".join(title_words(left))
    right_text = " ".join(title_words(right))
    sequence = SequenceMatcher(None, left_text, right_text).ratio()
    left_set, right_set = set(left_text.split()), set(right_text.split())
    union = left_set | right_set
    jaccard = len(left_set & right_set) / len(union) if union else 0.0
    return sequence, jaccard


def infer_year(row: dict[str, str]) -> str:
    explicit = clean(row.get("year", ""))
    if explicit:
        return explicit
    if row.get("source_database") == "arXiv":
        match = re.search(r"arxiv\.org/(?:abs|pdf)/(\d{2})(?:\d{2})\.", row.get("url", ""), re.I)
        if match:
            return str(2000 + int(match.group(1)))
    return ""


def read_screening_files(paths: Iterable[Path]) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    for path in paths:
        with path.open(encoding="utf-8-sig", newline="") as handle:
            for row_number, row in enumerate(csv.DictReader(handle), start=2):
                normalized = {key: clean(value) for key, value in row.items() if key}
                normalized["year"] = infer_year(normalized)
                normalized["_source_file"] = path.name
                normalized["_source_row"] = str(row_number)
                rows.append(normalized)
    return rows


def _merge_on_key(
    rows: list[dict[str, str]], union_find: UnionFind, key_name: str, method: str,
    edge_methods: dict[tuple[int, int], set[str]],
) -> None:
    seen: dict[str, int] = {}
    for index, row in enumerate(rows):
        key = normalize_doi(row.get(key_name, "")) if key_name == "doi" else normalize_title(row.get(key_name, ""))
        if not key:
            continue
        if key in seen:
            other = seen[key]
            union_find.union(other, index)
            edge_methods[tuple(sorted((other, index)))].add(method)
        else:
            seen[key] = index


def _fuzzy_candidates(rows: list[dict[str, str]]) -> set[tuple[int, int]]:
    document_frequency: Counter[str] = Counter()
    word_sets: list[set[str]] = []
    for row in rows:
        words = set(title_words(row.get("title", "")))
        word_sets.append(words)
        document_frequency.update(words)

    index: dict[str, list[int]] = defaultdict(list)
    for row_index, words in enumerate(word_sets):
        rare = sorted(words, key=lambda word: (document_frequency[word], -len(word), word))[:4]
        for word in rare:
            if document_frequency[word] <= 150:
                index[word].append(row_index)

    pairs: set[tuple[int, int]] = set()
    for members in index.values():
        for position, left in enumerate(members):
            for right in members[position + 1:]:
                pairs.add((left, right))
    return pairs


def deduplicate(
    rows: list[dict[str, str]],
    overrides: dict[frozenset[str], str] | None = None,
) -> tuple[list[dict[str, object]], list[dict[str, str]]]:
    overrides = overrides or {}
    union_find = UnionFind(len(rows))
    edge_methods: dict[tuple[int, int], set[str]] = defaultdict(set)
    _merge_on_key(rows, union_find, "doi", "DOI", edge_methods)
    _merge_on_key(rows, union_find, "title", "NORMALIZED_TITLE", edge_methods)

    url_indexes = {row.get("url", ""): index for index, row in enumerate(rows) if row.get("url", "")}
    for url_pair, decision in overrides.items():
        if decision != "MERGE" or len(url_pair) != 2:
            continue
        left_url, right_url = tuple(url_pair)
        if left_url in url_indexes and right_url in url_indexes:
            left, right = sorted((url_indexes[left_url], url_indexes[right_url]))
            union_find.union(left, right)
            edge_methods[(left, right)].add("MANUAL_OVERRIDE")

    ambiguous: list[dict[str, str]] = []
    for left, right in sorted(_fuzzy_candidates(rows)):
        if union_find.find(left) == union_find.find(right):
            continue
        url_pair = frozenset((rows[left].get("url", ""), rows[right].get("url", "")))
        if overrides.get(url_pair) == "KEEP_SEPARATE":
            continue
        sequence, jaccard = title_similarity(rows[left].get("title", ""), rows[right].get("title", ""))
        if sequence < 0.92 and jaccard < 0.85:
            continue
        author_ok = authors_compatible(rows[left].get("authors", ""), rows[right].get("authors", ""))
        year_ok = years_compatible(rows[left].get("year", ""), rows[right].get("year", ""))
        if author_ok and year_ok and (sequence >= 0.96 or jaccard >= 0.94):
            union_find.union(left, right)
            edge_methods[(left, right)].add("FUZZY_TITLE_AUTHOR_YEAR")
        else:
            ambiguous.append({
                "left_source": rows[left].get("source_database", ""),
                "left_title": rows[left].get("title", ""),
                "left_url": rows[left].get("url", ""),
                "right_source": rows[right].get("source_database", ""),
                "right_title": rows[right].get("title", ""),
                "right_url": rows[right].get("url", ""),
                "title_similarity": f"{sequence:.3f}",
                "token_jaccard": f"{jaccard:.3f}",
                "author_compatible": "YES" if author_ok else "NO",
                "year_compatible": "YES" if year_ok else "NO",
                "action": "REVIEW_ONLY",
            })

    grouped: dict[int, list[int]] = defaultdict(list)
    for index in range(len(rows)):
        grouped[union_find.find(index)].append(index)

    cluster_methods: dict[int, set[str]] = defaultdict(set)
    for (left, right), methods in edge_methods.items():
        cluster_methods[union_find.find(left)].update(methods)

    def canonical_key(index: int) -> tuple[int, int, int, str]:
        row = rows[index]
        return (
            SOURCE_ORDER.get(row.get("source_database", ""), 99),
            0 if normalize_doi(row.get("doi", "")) else 1,
            -len(row.get("abstract", "")),
            row.get("title", "").casefold(),
        )

    ordered_groups = sorted(grouped.values(), key=lambda members: canonical_key(min(members, key=canonical_key)))
    clusters: list[dict[str, object]] = []
    for members in ordered_groups:
        canonical_index = min(members, key=canonical_key)
        canonical = rows[canonical_index]
        root = union_find.find(canonical_index)
        clusters.append({
            "cluster_id": stable_cluster_id(canonical),
            "canonical_title": canonical.get("title", ""),
            "canonical_authors": canonical.get("authors", ""),
            "canonical_year": canonical.get("year", ""),
            "canonical_doi": normalize_doi(canonical.get("doi", "")),
            "canonical_url": canonical.get("url", ""),
            "canonical_abstract": max((rows[index].get("abstract", "") for index in members), key=len, default=""),
            "source_databases": ordered_sources(rows[index].get("source_database", "") for index in members),
            "query_ids": ordered_unique(value for index in members for value in split_multi(rows[index].get("query_ids", ""))),
            "query_families": ordered_unique(value for index in members for value in split_multi(rows[index].get("query_families", ""))),
            "mapped_rq": ordered_unique(value for index in members for value in split_multi(rows[index].get("mapped_rq", ""))),
            "record_count": len(members),
            "match_methods": ordered_unique(cluster_methods[root]),
            "duplicate_paper_ids": ordered_unique(value for index in members for value in split_multi(rows[index].get("duplicate_paper_id", ""))),
            "original_final_decisions": ordered_unique(value for index in members for value in split_multi(rows[index].get("final_decision", ""))),
            "member_indexes": members,
        })
    return clusters, ambiguous


def _contains(text: str, terms: Iterable[str]) -> bool:
    return any(term in text for term in terms)


def has_direct_title_signal(cluster: dict[str, object]) -> bool:
    title = clean(cluster.get("canonical_title", "")).casefold()
    domain = _contains(title, (
        "llm", "large language model", "large-language model", "language-model",
        "generative language model", "rag ", "rag-", "языков", "инференс",
    ))
    operational = _contains(title, (
        "serving", "service time", "latency", "throughput", "goodput",
        "queue", "batch", "schedul", "workload", "token", "decode", "decoding",
        "prefill", "kv cache", "kv-cache", "gpu", "resource", "contention", "slo",
        "hardware", "fail", "degrad", "recover", "availability", "performability",
        "fork-join", "retry", "performance", "measurement", "characteriz", "trace",
        "производитель", "очеред",
        "задерж", "обслужив", "надеж", "надёж", "восстанов",
    ))
    inference_with_state = "inference" in title and _contains(title, (
        "hardware", "fault", "fail", "recover", "degrad", "reliab", "resource",
        "stochastic", "performance", "measurement", "characteriz", "profil",
    ))
    return domain and (operational or inference_with_state)


def has_out_of_scope_title_signal(cluster: dict[str, object]) -> bool:
    title = clean(cluster.get("canonical_title", "")).casefold()
    training_only = _contains(
        title, ("pre-training", "pretraining", "training workload", "llm training")
    ) and not _contains(title, ("serving", "inference serving"))
    output_quality = _contains(title, (
        "hallucination", "factuality", "truthfulness", "prompt sampling", "llm safety",
        "answer correctness", "reasoning reliability", "judge reliability",
    )) and not _contains(title, ("serving", "latency", "performance", "hardware", "resource"))
    return training_only or output_quality


def suggest_rqs(cluster: dict[str, object]) -> str:
    text = (
        f"{clean(cluster.get('canonical_title', '')).casefold()} "
        f"{clean(cluster.get('canonical_abstract', '')).casefold()}"
    )
    suggestions: list[str] = []
    if _contains(text, (
        "service time", "token-dependent", "token dependent", "output length",
        "stochastic workload", "latency model", "performance model", "profil",
        "measurement", "characteriz", "workload trace",
    )):
        suggestions.append("RQ1")
    if _contains(text, (
        "queue", "batch", "schedul", "goodput", "slo", "tail latency", "admission",
        "routing", "load balanc", "contention",
    )):
        suggestions.append("RQ2")
    if _contains(text, (
        "fail-slow", "fail slow", "degrad", "recover", "hardware fault",
        "transient fault", "availability", "performability", "fault toler",
        "preemptible", "resilien",
    )):
        suggestions.append("RQ3")
    if _contains(text, (
        "multi-stage", "multistage", "workflow", "fork-join", "fork join",
        "bounded retry", "prioritized dag", "agentic llm serving",
        "multi-agent llm serving",
    )):
        suggestions.append("RQ4")
    return ordered_unique(suggestions)


def score_cluster(cluster: dict[str, object]) -> tuple[int, list[str]]:
    title = clean(cluster.get("canonical_title", "")).casefold()
    abstract = clean(cluster.get("canonical_abstract", "")).casefold()
    text = f"{title} {abstract}"
    score = 0
    rationale: list[str] = []

    llm = _contains(text, ("large language model", "large-language model", " llm", "llm ", "языков"))
    inference = _contains(text, ("inference", "serving", "decode", "decoding", "prefill", "kv cache", "kv-cache", "инференс"))
    if has_direct_title_signal(cluster):
        score += 16
        rationale.append("direct title signal for LLM inference/serving systems")
    elif llm and inference:
        score += 12
        rationale.append("LLM inference/serving appears outside the title")
    elif llm:
        score += 4
        rationale.append("LLM-related")

    dimensions = [
        ("service-time/workload", 8, ("service time", "token-dependent", "token dependent", "output length", "workload", "stochastic service", "latency distribution")),
        ("queueing/batching/scheduling", 8, ("queue", "queueing", "batching", "scheduler", "scheduling", "goodput", "tail latency", "slo", "contention")),
        ("degradation/recovery/reliability", 10, ("fail-slow", "fail slow", "degradation", "recovery", "failure", "performability", "availability", "semi-markov", "semi markov", "markov", "reliability")),
        ("workflow/composition/retry", 10, ("multi-stage", "multistage", "workflow", "fork-join", "fork join", "retry", "pipeline composition")),
        ("measurement/validation", 5, ("measurement", "trace", "benchmark", "empirical", "experiment", "validation", "evaluation")),
    ]
    for label, points, terms in dimensions:
        if _contains(text, terms):
            score += points
            rationale.append(label)

    sources = split_multi(cluster.get("source_databases", ""))
    if any(source != "arXiv" for source in sources):
        score += 3
        rationale.append("publisher/indexed source")
    if len(sources) > 1:
        score += 2
        rationale.append("found in multiple databases")

    try:
        year = int(clean(cluster.get("canonical_year", "")))
    except ValueError:
        year = 0
    if year >= 2022:
        score += 2

    negative_groups = [
        ("training-only signal", 10, ("training large language", "llm training", "pretraining", "fine-tuning", "finetuning")),
        ("output-quality signal", 9, ("hallucination", "factuality", "truthfulness", "answer correctness")),
        ("application-domain signal", 6, ("medical diagnosis", "education", "legal reasoning", "sentiment analysis", "recommendation system")),
    ]
    for label, penalty, terms in negative_groups:
        if _contains(text, terms) and not inference:
            score -= penalty
            rationale.append(label)

    return score, rationale


def rank_clusters(clusters: list[dict[str, object]]) -> list[dict[str, object]]:
    ranked: list[dict[str, object]] = []
    for cluster in clusters:
        row = dict(cluster)
        score, rationale = score_cluster(cluster)
        out_of_scope = has_out_of_scope_title_signal(cluster)
        if out_of_scope:
            score -= 30
            rationale.append("explicit training-only or output-reliability title signal")
        row["relevance_score"] = score
        row["suggested_rq"] = suggest_rqs(cluster)
        if clean(cluster.get("duplicate_paper_ids", "")):
            row["screening_bucket"] = "KNOWN_CORPUS"
        elif has_direct_title_signal(cluster) and not out_of_scope and score >= 18:
            row["screening_bucket"] = "CANDIDATE"
        else:
            row["screening_bucket"] = "LOWER_PRIORITY"
        row["score_rationale"] = "; ".join(rationale) if rationale else "no strong automated relevance signal"
        ranked.append(row)
    return sorted(
        ranked,
        key=lambda row: (
            0 if row["screening_bucket"] == "CANDIDATE" else 1 if row["screening_bucket"] == "LOWER_PRIORITY" else 2,
            -int(row["relevance_score"]),
            -len(split_multi(row.get("source_databases", ""))),
            clean(row.get("canonical_title", "")).casefold(),
        ),
    )


def build_shortlist(
    ranked: list[dict[str, object]], limit: int = 40,
    selections: list[dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    candidates = [row for row in ranked if row.get("screening_bucket") == "CANDIDATE"]
    selected: list[dict[str, object]] = []
    selection_metadata: dict[str, dict[str, str]] = {}
    selected_ids: set[str] = set()
    if selections is not None:
        by_id = {clean(row.get("cluster_id", "")): row for row in ranked}
        missing = [item["cluster_id"] for item in selections if item["cluster_id"] not in by_id]
        if missing:
            raise ValueError(f"Curated selection contains unknown cluster IDs: {', '.join(missing)}")
        for item in selections[:limit]:
            cluster_id = item["cluster_id"]
            selected.append(by_id[cluster_id])
            selected_ids.add(cluster_id)
            selection_metadata[cluster_id] = item
    else:
        per_rq_target = max(1, min(6, limit // 5))
        for rq in ("RQ1", "RQ2", "RQ3", "RQ4"):
            rq_rows = [row for row in candidates if rq in split_multi(row.get("suggested_rq", ""))]
            for row in rq_rows[:per_rq_target]:
                cluster_id = clean(row.get("cluster_id", ""))
                if cluster_id not in selected_ids and len(selected) < limit:
                    selected.append(row)
                    selected_ids.add(cluster_id)

        for row in candidates:
            cluster_id = clean(row.get("cluster_id", ""))
            if cluster_id not in selected_ids and len(selected) < limit:
                selected.append(row)
                selected_ids.add(cluster_id)
        selected.sort(key=lambda row: (-int(row["relevance_score"]), clean(row.get("canonical_title", "")).casefold()))
    output: list[dict[str, str]] = []
    for rank, row in enumerate(selected, start=1):
        metadata = selection_metadata.get(clean(row.get("cluster_id", "")), {})
        output.append({
            "shortlist_rank": str(rank),
            "shortlist_tier": "PRIMARY_REVIEW",
            "cluster_id": clean(row.get("cluster_id", "")),
            "title": clean(row.get("canonical_title", "")),
            "authors": clean(row.get("canonical_authors", "")),
            "year": clean(row.get("canonical_year", "")),
            "doi": clean(row.get("canonical_doi", "")),
            "url": clean(row.get("canonical_url", "")),
            "source_databases": clean(row.get("source_databases", "")),
            "query_families": clean(row.get("query_families", "")),
            "mapped_rq": clean(row.get("mapped_rq", "")),
            "suggested_rq": clean(row.get("suggested_rq", "")),
            "primary_rq": metadata.get("primary_rq", split_multi(row.get("suggested_rq", ""))[0] if split_multi(row.get("suggested_rq", "")) else ""),
            "relevance_score": str(row.get("relevance_score", "")),
            "score_rationale": clean(row.get("score_rationale", "")),
            "why_review": metadata.get("selection_reason", "Verify scope, contribution and full-text availability before inclusion"),
            "review_decision": "",
            "exclusion_reason": "",
            "reviewer_notes": "",
        })
    return output


def _write_csv(path: Path, fields: list[str], rows: Iterable[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def _record_map(rows: list[dict[str, str]], clusters: list[dict[str, object]]) -> list[dict[str, object]]:
    mapped: list[dict[str, object]] = []
    for cluster in clusters:
        for index in cluster["member_indexes"]:
            row = rows[index]
            mapped.append({
                "cluster_id": cluster["cluster_id"],
                "source_database": row.get("source_database", ""),
                "source_row": row.get("_source_row", ""),
                "title": row.get("title", ""),
                "authors": row.get("authors", ""),
                "year": row.get("year", ""),
                "doi": normalize_doi(row.get("doi", "")),
                "url": row.get("url", ""),
                "query_ids": row.get("query_ids", ""),
                "query_families": row.get("query_families", ""),
                "mapped_rq": row.get("mapped_rq", ""),
                "duplicate_paper_id": row.get("duplicate_paper_id", ""),
                "cluster_match_methods": cluster.get("match_methods", ""),
            })
    return mapped


def _shortlist_markdown(shortlist: list[dict[str, str]], stats: dict[str, int]) -> str:
    lines = [
        "# Cross-database shortlist for researcher review",
        "",
        "This file is a review aid, not a set of automated inclusion decisions.",
        "",
        "## Audit summary",
        "",
        f"- Input screening records: {stats['records']}",
        f"- Cross-database clusters: {stats['clusters']}",
        f"- Duplicate records collapsed: {stats['collapsed']}",
        f"- Clusters already represented in the frozen corpus: {stats['known']}",
        f"- Conservative fuzzy pairs left for manual review: {stats['ambiguous']}",
        f"- Primary shortlist: {len(shortlist)}",
        "",
        "## Required decision",
        "",
        "For each row, set `review_decision` in the CSV to `TITLE_ABSTRACT_INCLUDE` or "
        "`TITLE_ABSTRACT_EXCLUDE`; use a controlled exclusion reason for exclusions.",
        "",
        "## Primary shortlist",
        "",
        "| Rank | RQ | Year | Score | Paper | Sources |",
        "|---:|---|---:|---:|---|---|",
    ]
    for row in shortlist:
        title = row["title"].replace("|", "\\|")
        link = row["url"]
        paper = f"[{title}]({link})" if link else title
        lines.append(
            f"| {row['shortlist_rank']} | {row['primary_rq']} | {row['year']} | "
            f"{row['relevance_score']} | {paper} | {row['source_databases']} |"
        )
    lines.extend([
        "",
        "## Interpretation boundary",
        "",
        "The score is a transparent prioritization heuristic. It must not be used as an "
        "automatic exclusion rule or as evidence for a novelty claim.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screening", type=Path, action="append", required=True)
    parser.add_argument("--clusters-output", type=Path, required=True)
    parser.add_argument("--record-map-output", type=Path, required=True)
    parser.add_argument("--ambiguous-output", type=Path, required=True)
    parser.add_argument("--shortlist-output", type=Path, required=True)
    parser.add_argument("--summary-output", type=Path, required=True)
    parser.add_argument("--selection", type=Path)
    parser.add_argument("--duplicate-overrides", type=Path)
    parser.add_argument("--limit", type=int, default=40)
    args = parser.parse_args()

    rows = read_screening_files(args.screening)
    overrides: dict[frozenset[str], str] = {}
    if args.duplicate_overrides:
        with args.duplicate_overrides.open(encoding="utf-8-sig", newline="") as handle:
            for item in csv.DictReader(handle):
                pair = frozenset((clean(item.get("left_url", "")), clean(item.get("right_url", ""))))
                if len(pair) == 2:
                    overrides[pair] = clean(item.get("decision", "")).upper()
    clusters, ambiguous = deduplicate(rows, overrides=overrides)
    ranked = rank_clusters(clusters)
    selections = None
    if args.selection:
        with args.selection.open(encoding="utf-8-sig", newline="") as handle:
            selections = list(csv.DictReader(handle))
    shortlist = build_shortlist(ranked, args.limit, selections=selections)

    _write_csv(args.clusters_output, CLUSTER_FIELDS, ranked)
    _write_csv(args.record_map_output, RECORD_MAP_FIELDS, _record_map(rows, ranked))
    _write_csv(args.ambiguous_output, AMBIGUOUS_FIELDS, ambiguous)
    _write_csv(args.shortlist_output, SHORTLIST_FIELDS, shortlist)
    stats = {
        "records": len(rows),
        "clusters": len(clusters),
        "collapsed": len(rows) - len(clusters),
        "known": sum(row["screening_bucket"] == "KNOWN_CORPUS" for row in ranked),
        "ambiguous": len(ambiguous),
    }
    args.summary_output.write_text(_shortlist_markdown(shortlist, stats), encoding="utf-8")
    print(json.dumps({**stats, "shortlist": len(shortlist)}, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
