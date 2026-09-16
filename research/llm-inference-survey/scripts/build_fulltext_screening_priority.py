#!/usr/bin/env python3
"""Rank undecided screening candidates for reproducible full-text retrieval."""

from __future__ import annotations

import argparse
import csv
import json
import re
from pathlib import Path


OUTPUT_FIELDS = [
    "shortlist_rank", "global_rank", "priority_score", "priority_band", "priority_topics",
    "cluster_id", "title", "authors", "year", "doi", "url", "abstract",
    "source_databases", "query_ids", "query_families", "mapped_rq",
    "proposed_decision", "proposed_layer", "reason_code", "decision_rationale",
    "confidence", "metadata_enrichment",
]


BASE_SCORE = {
    "DIRECT_LLM_SYSTEM_EVIDENCE": 100,
    "DIRECT_LLM_SYSTEM_CANDIDATE": 88,
    "SUPPORTING_LLM_SYSTEM_EVIDENCE": 72,
    "TRANSFERABLE_FOUNDATIONAL_METHOD": 68,
    "DIRECT_SCOPE_BUT_WEAK_EVIDENCE": 52,
    "AMBIGUOUS_SCOPE_OR_EVIDENCE": 30,
    "DIRECT_TITLE_MISSING_ABSTRACT": 24,
    "FOUNDATIONAL_TITLE_MISSING_ABSTRACT": 22,
    "INSUFFICIENT_ABSTRACT": 15,
}


TOPIC_PATTERNS = [
    ("SERVICE_PROCESS", r"\b(service time|token-dependent|output length|ttft|tpot|inter-token|prefill|decode)\b"),
    ("QUEUEING_SCHEDULING", r"\b(queue|queueing|queuing|batch|schedul\w*|arrival|concurren\w*|workload|slo|sla|goodput|tail latency)\b"),
    ("DEGRADATION_RECOVERY", r"\b(fail-slow|degrad\w*|recover\w*|availability|fault\w*|breakdown|system reliability|failover)\b"),
    ("WORKFLOW_COMPOSITION", r"\b(workflow\w*|multi-stage|fork.?join|bounded retr\w*|dag\b|agent serving)\b"),
    ("STOCHASTIC_FOUNDATION", r"\b(stochastic|semi.?markov|ctmc|random environment|distribution|closed-form|theorem)\b"),
]


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def topic_tags(row: dict[str, str]) -> list[str]:
    text = f"{clean(row.get('title'))} {clean(row.get('abstract'))}".casefold()
    return [name for name, pattern in TOPIC_PATTERNS if re.search(pattern, text)]


def priority_score(row: dict[str, str]) -> int:
    reason = clean(row.get("reason_code", ""))
    score = BASE_SCORE.get(reason, 10)
    tags = topic_tags(row)
    score += 12 * len(tags)
    text = f"{clean(row.get('title'))} {clean(row.get('abstract'))}".casefold()
    if re.search(r"\b(we measure|measurement|empirical|trace-driven|experiment|simulation|analytical model|we derive)\b", text):
        score += 8
    if re.search(r"\b(a100|h100|gpu|vllm|sglang|tgi|llama)\b", text):
        score += 4
    if re.search(r"\b(hallucination|factuality|membership inference|jailbreak|toxicity)\b", text):
        score -= 25
    if re.search(r"\b(llm-guided|llm-generated|using (?:an? )?llm)\b", text) and not re.search(r"\b(llm serving|llm inference|serving llm)\b", text):
        score -= 18
    return score


def rank_candidates(rows: list[dict[str, str]]) -> list[dict[str, str]]:
    candidates = [
        row for row in rows
        if row.get("proposed_decision") in {"TITLE_ABSTRACT_INCLUDE", "PENDING_REVIEW"}
    ]
    ranked = sorted(
        candidates,
        key=lambda row: (-priority_score(row), clean(row.get("cluster_id", ""))),
    )
    output: list[dict[str, str]] = []
    for index, row in enumerate(ranked, start=1):
        score = priority_score(row)
        enriched = dict(row)
        enriched.update({
            "global_rank": str(index),
            "priority_score": str(score),
            "priority_band": "P1" if score >= 120 else "P2" if score >= 85 else "P3",
            "priority_topics": ";".join(topic_tags(row)),
        })
        output.append(enriched)
    return output


def select_balanced_shortlist(
    ranked: list[dict[str, str]],
    limit: int,
    minimums: dict[str, int],
) -> list[dict[str, str]]:
    selected: list[dict[str, str]] = []
    selected_ids: set[str] = set()
    for topic, minimum in minimums.items():
        for row in ranked:
            if sum(topic in item.get("priority_topics", "").split(";") for item in selected) >= minimum:
                break
            cluster_id = clean(row.get("cluster_id", ""))
            if cluster_id in selected_ids or topic not in row.get("priority_topics", "").split(";"):
                continue
            selected.append(row)
            selected_ids.add(cluster_id)
            if len(selected) >= limit:
                return [dict(item, shortlist_rank=str(index)) for index, item in enumerate(selected, start=1)]
    for row in ranked:
        cluster_id = clean(row.get("cluster_id", ""))
        if cluster_id in selected_ids:
            continue
        selected.append(row)
        selected_ids.add(cluster_id)
        if len(selected) >= limit:
            break
    return [dict(item, shortlist_rank=str(index)) for index, item in enumerate(selected, start=1)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--min-degradation", type=int, default=30)
    parser.add_argument("--min-workflow", type=int, default=30)
    parser.add_argument("--min-foundation", type=int, default=20)
    args = parser.parse_args()

    with args.input.open(encoding="utf-8-sig", newline="") as handle:
        ranked = rank_candidates(list(csv.DictReader(handle)))
    selected = select_balanced_shortlist(
        ranked,
        max(0, args.limit),
        {
            "DEGRADATION_RECOVERY": max(0, args.min_degradation),
            "WORKFLOW_COMPOSITION": max(0, args.min_workflow),
            "STOCHASTIC_FOUNDATION": max(0, args.min_foundation),
        },
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(selected)
    print(json.dumps({
        "eligible_candidates": len(ranked),
        "shortlist_size": len(selected),
        "p1": sum(row["priority_band"] == "P1" for row in selected),
        "p2": sum(row["priority_band"] == "P2" for row in selected),
        "p3": sum(row["priority_band"] == "P3" for row in selected),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
