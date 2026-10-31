"""Bounded descriptive summaries of validated client-only pilot attempts."""

from collections import Counter
from collections.abc import Mapping, Sequence
from math import isfinite
from statistics import mean, median

from paper1.pilot_validation import PilotValidationReport, _observation_digest
from paper1.records import RequestRecord


def _summary(rows: list[dict], metric: str) -> str:
    values = [
        r[metric]
        for r in rows
        if r["request_status"] == "COMPLETED"
        and not r["censored"]
        and r[metric] is not None
        and isfinite(r[metric])
    ]
    if not values:
        return "n=0; n/a"
    return (
        f"n={len(values)}; mean {mean(values):.3f}; median {median(values):.3f}; "
        f"min {min(values):.3f}; max {max(values):.3f}"
    )


def render_pilot_markdown(
    validation: PilotValidationReport, requests: Sequence[RequestRecord | Mapping]
) -> str:
    """Render observed measurement/smoke rows; warm-up never enters summaries.

    Durations summarize finite, uncensored completions only, with sample counts.
    Stop categories use reported finish reasons, never the configured token cap
    as a substitute for observed output length.
    """
    lines = [f"# WP2-A pilot: {validation.run_id}", "", f"Status: {validation.status}", ""]
    if not validation.valid:
        return "\n".join(
            [
                *lines,
                "Evidence validation failed; descriptive summary withheld.",
                *[f"- {reason}" for reason in validation.reasons],
                "",
            ]
        )
    rows = [
        r.model_dump(mode="json") if isinstance(r, RequestRecord) else dict(r) for r in requests
    ]
    try:
        matches = _observation_digest(rows) == validation.observation_sha256
    except (TypeError, ValueError):
        matches = False
    if not matches:
        raise ValueError("requests differ from the validated observation snapshot")
    planned_ids = {p["request_id"] for p in validation.planned_workload}
    rows = [
        r
        for r in rows
        if r["workload_cell_id"] != "warmup-reference" and r["request_id"] in planned_ids
    ]
    completed = sum(r["request_status"] == "COMPLETED" for r in rows)
    counts = Counter(r["request_status"] for r in rows)
    stops = Counter(r["finish_reason"] for r in rows if r["request_status"] == "COMPLETED")
    lines += [
        (
            f"Scope: {validation.phase}; PILOT_DEBUG; sequential closed-loop Mac pilot; "
            f"{validation.planned_measurement} planned attempts in 12 input/output-cap cells."
        ),
        "CLIENT_ONLY. One outstanding client request; no server concurrency inference.",
        (
            "Server metrics: unavailable (queue, service, total, decode, scheduling, admitted "
            "concurrency and queue state)."
        ),
        "",
        (
            f"Attempted: {len(rows)}; Completed: {completed}; Failed: {len(rows) - completed}; "
            f"Undispatched: {validation.undispatched_measurement}."
        ),
        (
            f"Timeouts: {counts['TIMED_OUT']}; Rejections: {counts['REJECTED']}; "
            f"Cancellations: {counts['CANCELLED']}; Censored: {sum(r['censored'] for r in rows)}."
        ),
        (
            f"EOS/stop: {stops['stop']}; Cap: {stops['length']}; "
            f"Other/unknown completed finish reasons: {completed - stops['stop'] - stops['length']}."
        ),
        "Stop counts follow reported finish reasons. Output caps are not fixed output lengths.",
        "Token mismatches: 0 (required by independent validation).",
        f"Warm-up excluded: {validation.warmup_attempted} retained attempts.",
        "",
        (
            "Durations below are client-observed milliseconds for finite, uncensored completions only; "
            "n is the available count for each metric."
        ),
        f"client-observed completion: {_summary(rows, 'client_total_ms')}.",
        f"client-observed TTFT: {_summary(rows, 'client_ttft_ms')}.",
        "",
        (
            "| Input tokens | Output cap | Attempted | Completed | Failed | Undispatched | "
            "EOS/stop | Cap | Timeouts | Rejections | Censored |"
        ),
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    cells = Counter(
        (p["input_tokens"], p["output_tokens_max"]) for p in validation.planned_workload
    )
    for (n, cap), planned in sorted(cells.items()):
        group = [
            r for r in rows if (r["expected_input_tokens"], r["output_tokens_max"]) == (n, cap)
        ]
        successes = sum(r["request_status"] == "COMPLETED" for r in group)
        statuses = Counter(r["request_status"] for r in group)
        finish = Counter(r["finish_reason"] for r in group if r["request_status"] == "COMPLETED")
        lines.append(
            f"| {n} | {cap} | {len(group)} | {successes} | {len(group) - successes} | "
            f"{planned - len(group)} | {finish['stop']} | {finish['length']} | "
            f"{statuses['TIMED_OUT']} | {statuses['REJECTED']} | "
            f"{sum(r['censored'] for r in group)} |"
        )
    lines += [
        "",
        "Per-cell client-observed durations (milliseconds):",
        "",
        "| Input tokens | Output cap | Completion | TTFT |",
        "|---|---|---|---|",
    ]
    for n, cap in sorted(cells):
        group = [
            r for r in rows if (r["expected_input_tokens"], r["output_tokens_max"]) == (n, cap)
        ]
        lines.append(
            f"| {n} | {cap} | {_summary(group, 'client_total_ms')} | "
            f"{_summary(group, 'client_ttft_ms')} |"
        )
    limitations = (
        "Engineering evidence only. These 12 observations do not estimate a distribution, "
        "tail latency, service time, waiting time, deadline reliability, or model adequacy. "
        "They do not support inferential cell comparisons or main-study qualification."
        if validation.phase == "SMOKE"
        else (
            "Engineering evidence only; no distribution fitting, inferential cell comparisons, "
            "or main-study qualification."
        )
    )
    lines += [
        "",
        f"{limitations} Synthetic prompts do not establish traffic representativeness.",
        "",
    ]
    return "\n".join(lines)
