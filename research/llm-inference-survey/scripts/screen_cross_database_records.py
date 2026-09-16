#!/usr/bin/env python3
"""Create auditable AI-assisted screening proposals from deduplicated records.

The script writes proposals only. It never populates a researcher's final
decision. Full-text decisions already recorded for the reviewed shortlist take
precedence over title/abstract heuristics.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable


OUTPUT_FIELDS = [
    "cluster_id", "title", "authors", "year", "doi", "url", "abstract",
    "source_databases", "query_ids", "query_families", "mapped_rq",
    "record_count", "duplicate_paper_ids", "proposed_decision",
    "proposed_layer", "reason_code", "decision_rationale", "confidence",
    "requires_human_review", "decision_basis", "reviewer_decision",
    "metadata_enrichment", "reviewer_exclusion_reason", "reviewer_notes",
]


def clean(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def contains(text: str, terms: Iterable[str]) -> bool:
    return any(term in text for term in terms)


def _result(
    decision: str,
    layer: str,
    reason: str,
    rationale: str,
    confidence: str,
    human_review: str,
    basis: str = "TITLE_ABSTRACT",
) -> dict[str, str]:
    return {
        "proposed_decision": decision,
        "proposed_layer": layer,
        "reason_code": reason,
        "decision_rationale": rationale,
        "confidence": confidence,
        "requires_human_review": human_review,
        "decision_basis": basis,
    }


def propose_screening(
    cluster: dict[str, str],
    reviewed: dict[str, dict[str, str]] | None = None,
) -> dict[str, str]:
    reviewed = reviewed or {}
    cluster_id = clean(cluster.get("cluster_id", ""))

    if clean(cluster.get("duplicate_paper_ids", "")):
        return _result(
            "DUPLICATE", "EXISTING_CORPUS", "EXISTING_CORPUS_MATCH",
            "DOI or normalized bibliographic identity matches the frozen corpus.",
            "HIGH", "NO", "BIBLIOGRAPHIC_MATCH",
        )

    if cluster_id in reviewed:
        review = reviewed[cluster_id]
        role = clean(review.get("new_shortlist_role", "")).upper()
        basis = clean(review.get("decision_basis", "")) or "FULLTEXT"
        limitation = clean(review.get("important_limitation", ""))
        if role == "BOUNDARY":
            return _result(
                "FULLTEXT_EXCLUDE", "OUT_OF_SCOPE", "FULLTEXT_SCOPE_MISMATCH",
                limitation or "Full-text review placed the paper outside the review scope.",
                "HIGH", "YES", basis,
            )
        if role in {"CORE", "SUPPORTING"}:
            return _result(
                "FULLTEXT_INCLUDE", "CORE_LLM" if role == "CORE" else "SUPPORTING",
                f"FULLTEXT_REVIEWED_{role}",
                limitation or f"Full-text review classified the paper as {role.casefold()} evidence.",
                "HIGH", "YES", basis,
            )

    title = clean(cluster.get("canonical_title", cluster.get("title", ""))).casefold()
    abstract = clean(cluster.get("canonical_abstract", cluster.get("abstract", ""))).casefold()
    text = f"{title} {abstract}"

    title_has_llm = contains(title, (
        "large language model", "large-language model", " llm", "llm ",
        "autoregressive transformer", "generative language model", "инференс",
        "больших языковых моделей",
    ))
    title_has_direct_system_scope = contains(title, (
        "inference", "serving", "service time", "latency", "throughput",
        "queue", "batch", "schedul", "routing", "load balanc", "contention",
        "kv cache", "kv-cache", "fail-slow", "degrad", "recover",
        "availability", "performability", "workflow", "fork-join", "retry",
        "performance", "platform", "deployment",
        "производитель", "очеред", "задерж", "обслужив", "восстанов", "надёж",
    ))
    title_foundational_signal = contains(title, (
        "queueing", "queuing", "queue with server", "service-time distribution",
        "waiting-time distribution", "response-time distribution", "server breakdown",
        "server repair", "semi-markov", "semi markov", "markov-modulated",
        "markov modulated", "random environment", "performability", "fork-join queue",
        "fork join queue", "stochastic workflow", "retrial queue", "server vacation",
        "теория массового обслуживания", "полумарков", "случайной сред",
    ))
    if not abstract and title_foundational_signal:
        return _result(
            "PENDING_REVIEW", "UNRESOLVED", "FOUNDATIONAL_TITLE_MISSING_ABSTRACT",
            "The title names a potentially transferable mathematical method, but the abstract is missing.",
            "LOW", "YES",
        )
    if not abstract and title_has_llm and title_has_direct_system_scope:
        return _result(
            "PENDING_REVIEW", "UNRESOLVED", "DIRECT_TITLE_MISSING_ABSTRACT",
            "The title is directly in scope, but an abstract or full text is required before inclusion.",
            "LOW", "YES",
        )
    if not abstract and title_has_llm:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "TITLE_ONLY_LLM_NO_SYSTEM_SCOPE",
            "The title identifies an LLM application or capability but no inference-serving performance or system-reliability object.",
            "MEDIUM", "YES", "TITLE_ONLY",
        )
    if not abstract and title_has_direct_system_scope:
        return _result(
            "PENDING_REVIEW", "UNRESOLVED", "INSUFFICIENT_ABSTRACT",
            "The title has a possible systems signal, but an abstract is required to establish review scope.",
            "LOW", "YES", "TITLE_ONLY",
        )
    if not abstract:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "TITLE_ONLY_NO_SCOPE_SIGNAL",
            "The title contains neither an LLM-serving system object nor a transferable mathematical method.",
            "MEDIUM", "YES", "TITLE_ONLY",
        )

    training = contains(text, (
        "pre-training", "pretraining", "llm training", "training large language",
        "distributed training", "training job", "model training failure",
    ))
    serving_counter_signal = contains(text, (
        "inference serving", "serving system", "online inference", "inference latency",
        "inference throughput", "inference framework", "inference engine",
    ))
    if training and not serving_counter_signal:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "TRAINING_ONLY",
            "The study concerns model training rather than LLM inference or serving.",
            "HIGH", "YES",
        )

    output_quality = contains(text, (
        "hallucination", "factuality", "truthfulness", "semantic robustness",
        "answer correctness", "reasoning reliability", "judge reliability",
        "prompt robustness", "safety alignment", "toxicity",
    ))
    system_counter_signal = contains(text, (
        "system reliability", "service reliability", "hardware fault", "fail-slow",
        "availability", "recovery latency", "serving latency", "resource failure",
    ))
    if output_quality and not system_counter_signal:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE",
            "OUTPUT_RELIABILITY_NOT_SYSTEM_RELIABILITY",
            "Reliability refers to answer quality, factuality, safety, or semantic robustness.",
            "HIGH", "YES",
        )

    if contains(title, (
        "membership inference", "attribute inference attack", "model inversion",
        "privacy inference attack", "semantic inference attack",
    )):
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "SECURITY_INFERENCE_NOT_SERVING",
            "Here inference denotes a privacy or security attack rather than LLM request serving.",
            "HIGH", "YES",
        )

    llm_as_tool = contains(title, (
        "llm-generated optimization", "llm generated optimization",
        "llm-generated scheduling", "llm generated scheduling",
        "llm-based reasoning for", "llm based reasoning for",
        "large language model-based scheduler", "large language model based scheduler",
    ))
    if llm_as_tool:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "LLM_USED_AS_TOOL_NOT_SERVED_SYSTEM",
            "The LLM generates or chooses a schedule; the measured system is not an LLM inference-serving workload.",
            "HIGH", "YES",
        )

    capability_title = contains(title, (
        "emergent abilities", "reasoning abilities", "reasoning capability",
        "benchmarking capabilities", "language understanding", "factual accuracy",
        "question answering accuracy", "model quality", "answer quality",
    ))
    if capability_title:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "LLM_WITHOUT_SYSTEM_SCOPE",
            "The primary object is LLM capability or answer quality; incidental latency reporting does not make it a serving-system study.",
            "HIGH", "YES",
        )

    low_level_title = contains(title, (
        "quantization", "quantized", "pruning", "compression", "compressed",
        "kernel", "gemm", "operator fusion", "attention accelerator",
        "accelerator architecture", "processing-in-memory", "processing in memory",
        "chiplet", "sparsity", "sparse attention", "low-bit", "low bit",
    ))
    service_behavior_signal = contains(text, (
        "request latency", "end-to-end latency", "tail latency", "time to first token",
        "ttft", "time per output token", "tpot", "inter-token latency", "goodput",
        "queueing delay", "waiting time", "arrival rate", "arrival process", "bursty",
        "concurrent request", "multi-request", "online workload", "production workload",
        "serving system", "inference service", "continuous batching", "scheduler",
        "scheduling", "serving workload", "inference workload",
        "autoscaling", "capacity planning", "service-level objective", "service level objective",
        "failover latency", "recovery time", "availability",
    ))
    if low_level_title and not service_behavior_signal:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE",
            "LOW_LEVEL_OPTIMIZATION_NO_SERVICE_MODEL",
            "The work optimizes a kernel, representation, or accelerator but does not expose request-level serving behavior usable by the review model.",
            "HIGH", "YES",
        )

    llm_terms = (
        "large language model", "large-language model", " llm", "llm ",
        "autoregressive transformer", "generative language model", "инференс",
        "больших языковых моделей",
    )
    llm_signal = contains(text, llm_terms)
    title_llm_signal = contains(title, llm_terms)
    operational_terms = (
        "inference", "serving", "service time", "latency", "throughput", "goodput",
        "time to first token", "ttft", "time per output token", "tpot", "queue",
        "batch", "schedul", "routing", "load balanc", "contention", "kv cache",
        "kv-cache", "gpu", "resource", "fail", "degrad", "recover", "availability",
        "performability", "workflow", "fork-join", "fork join", "retry",
        "производитель", "очеред", "задерж", "обслужив", "восстанов", "надёж",
    )
    system_signal = contains(text, operational_terms)
    title_operational_signal = contains(title, operational_terms)
    abstract_explicit_direct = contains(abstract, (
        "llm inference serving", "large language model inference",
        "large language model serving", "serving large language models",
        "generative llm inference", "autoregressive transformer inference",
    ))
    evidence_signal = contains(text, (
        "we measure", "we evaluate", "we benchmark", "we model", "we derive",
        "we simulate", "experiment", "empirical", "trace", "simulation",
        "analytical model", "stochastic model", "performance model", "evaluation",
        "measurement", "theorem", "closed-form", "distribution",
    ))
    direct_title_scope = title_operational_signal and (
        title_llm_signal or abstract_explicit_direct
    )
    if direct_title_scope and llm_signal and system_signal and evidence_signal and service_behavior_signal:
        return _result(
            "TITLE_ABSTRACT_INCLUDE", "CORE_LLM", "DIRECT_LLM_SYSTEM_EVIDENCE",
            "The title/abstract links LLM inference or serving to a model, measurement, simulation, or reproducible systems evaluation.",
            "HIGH", "YES",
        )

    if (
        title_operational_signal and not title_llm_signal and llm_signal
        and evidence_signal and service_behavior_signal
    ):
        return _result(
            "TITLE_ABSTRACT_INCLUDE", "SUPPORTING", "SUPPORTING_LLM_SYSTEM_EVIDENCE",
            "The system-oriented title and abstract provide request-level evidence applicable to LLM serving, although the title does not name LLMs explicitly.",
            "MEDIUM", "YES",
        )

    llm_system_subject_title = contains(title, (
        "llm serving", "serving llm", "serving large language model",
        "serving large-language model", "large language model serving",
        "llm inference", "large language model inference",
        "large-language model inference", "inference of large language model",
        "inference for large language model", "llm workload", "llm deployment",
        "llm workflow", "llm service",
    ))
    if direct_title_scope and llm_system_subject_title and evidence_signal:
        return _result(
            "TITLE_ABSTRACT_INCLUDE", "CORE_LLM", "DIRECT_LLM_SYSTEM_CANDIDATE",
            "The title makes LLM inference/serving the system object and the abstract reports empirical, analytical, or simulation evidence; full text is required to confirm usable service-level detail.",
            "MEDIUM", "YES",
        )

    if direct_title_scope:
        return _result(
            "PENDING_REVIEW", "UNRESOLVED", "DIRECT_SCOPE_BUT_WEAK_EVIDENCE",
            "The title is directly in scope, but the abstract does not clearly establish a model, measurement, simulation, or reproducible evaluation.",
            "LOW", "YES",
        )

    foundational_topic = title_foundational_signal
    foundational_method = contains(text, (
        "derive", "analytical", "closed-form", "stationary", "distribution",
        "stochastic model", "simulation", "approximation", "theorem", "bound",
        "марков", "модель", "распределен", "распределён",
    ))
    if foundational_topic and foundational_method:
        return _result(
            "TITLE_ABSTRACT_INCLUDE", "FOUNDATIONAL",
            "TRANSFERABLE_FOUNDATIONAL_METHOD",
            "The study provides a transferable queueing, reliability, random-environment, or workflow-composition method.",
            "MEDIUM", "YES",
        )

    if title_llm_signal and not title_operational_signal:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "LLM_WITHOUT_SYSTEM_SCOPE",
            "The paper studies an LLM capability, application, or model technique without a direct inference-serving performance or system-reliability object.",
            "MEDIUM", "YES",
        )

    if not title_llm_signal and not title_operational_signal:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "NO_DIRECT_TITLE_SCOPE",
            "The title does not identify an LLM inference/serving system or a transferable mathematical method; abstract-only mentions are insufficient for inclusion.",
            "MEDIUM", "YES",
        )

    agent_signal = contains(text, (
        "agent framework", "multi-agent framework", "llm agent framework",
        "agentic framework", "autonomous agent",
    ))
    metric_signal = contains(text, (
        "latency", "throughput", "service time", "queue", "resource utilization",
        "availability", "recovery", "failure", "performance evaluation",
    ))
    if agent_signal and not metric_signal:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "AGENT_FRAMEWORK_NO_SYSTEM_EVIDENCE",
            "The agent framework reports no usable latency, reliability, or resource-behavior model or measurement.",
            "HIGH", "YES",
        )

    kernel_signal = contains(title, (
        "kernel", "matrix multiplication", "gemm", "operator fusion", "cuda kernel",
        "quantization algorithm", "accelerator design",
    ))
    if kernel_signal and not contains(text, ("serving", "service model", "queue", "workload")):
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "KERNEL_ONLY",
            "The optimization is confined to a kernel or accelerator and is not connected to the review's system model.",
            "HIGH", "YES",
        )

    if not llm_signal and not foundational_topic:
        return _result(
            "TITLE_ABSTRACT_EXCLUDE", "OUT_OF_SCOPE", "NON_LLM_NON_TRANSFERABLE",
            "No direct LLM inference/serving object or transferable queueing, reliability, performability, or workflow method is evident.",
            "MEDIUM", "YES",
        )

    return _result(
        "PENDING_REVIEW", "UNRESOLVED", "AMBIGUOUS_SCOPE_OR_EVIDENCE",
        "The record may be relevant, but title/abstract evidence is insufficient for a confident inclusion or exclusion proposal.",
        "LOW", "YES",
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def reviewed_lookup(path: Path | None) -> dict[str, dict[str, str]]:
    if not path:
        return {}
    return {clean(row.get("cluster_id", "")): row for row in read_csv(path)}


def enrichment_lookup(path: Path | None) -> dict[str, dict[str, str]]:
    if not path:
        return {}
    return {
        clean(row.get("url", "")): row
        for row in read_csv(path)
        if clean(row.get("url", ""))
    }


def apply_enrichment(
    cluster: dict[str, str], enrichment_by_url: dict[str, dict[str, str]],
) -> tuple[dict[str, str], str]:
    enriched = dict(cluster)
    metadata = enrichment_by_url.get(clean(cluster.get("canonical_url", "")), {})
    if not metadata:
        return enriched, ""
    for target, source in (
        ("canonical_title", "verified_title"),
        ("canonical_authors", "authors"),
        ("canonical_year", "year"),
        ("canonical_doi", "doi"),
        ("canonical_abstract", "abstract"),
    ):
        if not clean(enriched.get(target, "")) and clean(metadata.get(source, "")):
            enriched[target] = clean(metadata[source])
    sources = []
    if clean(metadata.get("elsevier_status", "")) == "VERIFIED":
        sources.append("ELSEVIER")
    if clean(metadata.get("openalex_status", "")) == "VERIFIED":
        sources.append("OPENALEX")
    return enriched, ";".join(sources)


def build_master(
    clusters: list[dict[str, str]],
    reviewed: dict[str, dict[str, str]] | None = None,
    enrichment_by_url: dict[str, dict[str, str]] | None = None,
) -> list[dict[str, str]]:
    enrichment_by_url = enrichment_by_url or {}
    output: list[dict[str, str]] = []
    for original_cluster in clusters:
        cluster, metadata_enrichment = apply_enrichment(original_cluster, enrichment_by_url)
        proposal = propose_screening(cluster, reviewed)
        output.append({
            "cluster_id": clean(cluster.get("cluster_id", "")),
            "title": clean(cluster.get("canonical_title", "")),
            "authors": clean(cluster.get("canonical_authors", "")),
            "year": clean(cluster.get("canonical_year", "")),
            "doi": clean(cluster.get("canonical_doi", "")),
            "url": clean(cluster.get("canonical_url", "")),
            "abstract": clean(cluster.get("canonical_abstract", "")),
            "source_databases": clean(cluster.get("source_databases", "")),
            "query_ids": clean(cluster.get("query_ids", "")),
            "query_families": clean(cluster.get("query_families", "")),
            "mapped_rq": clean(cluster.get("mapped_rq", "")),
            "record_count": clean(cluster.get("record_count", "")),
            "duplicate_paper_ids": clean(cluster.get("duplicate_paper_ids", "")),
            **proposal,
            "reviewer_decision": "",
            "metadata_enrichment": metadata_enrichment,
            "reviewer_exclusion_reason": "",
            "reviewer_notes": "",
        })
    return output


def select_exclusion_audit(
    rows: list[dict[str, str]], fraction: float = 0.10,
) -> list[dict[str, str]]:
    strata: dict[tuple[str, str], list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        if row.get("proposed_decision") != "TITLE_ABSTRACT_EXCLUDE":
            continue
        source = clean(row.get("source_databases", "")) or "UNKNOWN_SOURCE"
        reason = clean(row.get("reason_code", "")) or "UNKNOWN_REASON"
        strata[(source, reason)].append(row)

    selected: list[dict[str, str]] = []
    for key in sorted(strata):
        members = sorted(
            strata[key],
            key=lambda row: hashlib.sha256(clean(row.get("cluster_id", "")).encode()).hexdigest(),
        )
        count = max(1, math.ceil(len(members) * fraction))
        selected.extend(members[:count])
    return selected


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OUTPUT_FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summary_markdown(master: list[dict[str, str]], uncertain: list[dict[str, str]], audit: list[dict[str, str]]) -> str:
    decisions = Counter(row["proposed_decision"] for row in master)
    reasons = Counter(row["reason_code"] for row in master)
    sources = Counter()
    for row in master:
        for source in row["source_databases"].split(";"):
            if source:
                sources[source] += 1
    lines = [
        "# AI-assisted cross-database screening gate",
        "",
        "These are screening proposals, not final researcher decisions.",
        "",
        "## Counts",
        "",
        f"- Deduplicated clusters: {len(master)}",
        f"- Records requiring explicit researcher confirmation: {sum(row['requires_human_review'] == 'YES' for row in master)}",
        f"- Uncertain title/abstract cases: {len(uncertain)}",
        f"- Stratified exclusion-audit sample: {len(audit)}",
        "",
        "### Proposed decisions",
        "",
    ]
    lines.extend(f"- `{key}`: {value}" for key, value in sorted(decisions.items()))
    lines.extend(["", "### Reason codes", ""])
    lines.extend(f"- `{key}`: {value}" for key, value in sorted(reasons.items()))
    lines.extend(["", "### Source coverage", ""])
    lines.extend(f"- {key}: {value} clusters" for key, value in sorted(sources.items()))
    lines.extend([
        "", "## Approval boundary", "",
        "Only `PENDING_REVIEW` rows and the stratified exclusion sample should be reviewed first. "
        "The source screening sheets and PRISMA counts must not be updated until the researcher confirms this gate.",
        "",
    ])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clusters", type=Path, required=True)
    parser.add_argument("--fulltext-review", type=Path)
    parser.add_argument("--metadata-enrichment", type=Path)
    parser.add_argument("--master-output", type=Path, required=True)
    parser.add_argument("--uncertain-output", type=Path, required=True)
    parser.add_argument("--audit-output", type=Path, required=True)
    parser.add_argument("--summary-output", type=Path, required=True)
    parser.add_argument("--audit-fraction", type=float, default=0.10)
    args = parser.parse_args()

    master = build_master(
        read_csv(args.clusters),
        reviewed_lookup(args.fulltext_review),
        enrichment_lookup(args.metadata_enrichment),
    )
    uncertain = [row for row in master if row["proposed_decision"] == "PENDING_REVIEW"]
    audit = select_exclusion_audit(master, args.audit_fraction)
    write_csv(args.master_output, master)
    write_csv(args.uncertain_output, uncertain)
    write_csv(args.audit_output, audit)
    args.summary_output.write_text(summary_markdown(master, uncertain, audit), encoding="utf-8")
    print(json.dumps({
        "clusters": len(master),
        "uncertain": len(uncertain),
        "audit": len(audit),
        "decisions": Counter(row["proposed_decision"] for row in master),
    }, ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
