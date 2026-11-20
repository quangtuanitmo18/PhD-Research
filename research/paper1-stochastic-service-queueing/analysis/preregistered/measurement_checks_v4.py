"""Per-run measurement checks of campaign v4 (signed DR-4 section 4; spec v4 item S8).

Pure functions over plain inputs; every check returns a JSON-serialisable report with a
``status`` and the numbers behind it. Nothing here reads a model output, fits anything or looks
at a split: the checks are infrastructure checks on what was measured.

| Check | Criterion (DR-4 section 4) | Consequence |
|---|---|---|
| M1 | ``|W + S - T| <= 1 microsecond`` on every completed row | run not usable |
| M2 | preemption count; expected 0; above 0.1 % of requests flag for a separate record | reported |
| M3 | KV-cache peak from the out-of-band 1 Hz sampler | reported |
| M4 | p99 of (send time - planned send time) below 5 ms | fix before DEV |
| M5 | drain evidence: drained, nothing active or waiting at the origin | no empty-start reference |
| M7 | observations that hit the output-cap fallback (DR-3 R3.10) | recorded |
| M8 | N repeatability on the repeat subset, **per MIX1 mark** (signed 2026-11-16) | reported |
| M9 | share of unresolved requests; above 1 % the run's p99 is a lower bound | reported |

M6 (trajectory reconstruction, DR-2 R2.2) is the gate of the service-rate estimator
(``analysis/main``, spec item S1) and is not duplicated here.

The sampler pair of pilot v4 (signed run table of 2026-11-16): the sampler-off run reuses the
request rows and the arrival schedule of the first 1 100 attempts of the sampler-on run, so the
two differ only in the sampler. ``sampler_pair`` compares their p99 generator lag; criterion
stated in advance: the sampler may raise it by at most 1 ms.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Mapping, Sequence
from typing import Any, Final

M1_TOLERANCE_MS: Final = 1e-3  # 1 microsecond
M2_FLAG_SHARE: Final = 0.001
M3_MIN_SAMPLE_SHARE: Final = 0.8  # of the run's seconds at 1 Hz
M4_P99_LIMIT_MS: Final = 5.0
M9_LOWER_BOUND_SHARE: Final = 0.01
SAMPLER_PAIR_LIMIT_MS: Final = 1.0
SAMPLER_PAIR_BOOTSTRAP: Final = 2000
MIX1_MARKS: Final = (64, 256, 1024, 4096)
COMPLETED: Final = "COMPLETED"

PASS, FAIL, REPORTED, FLAGGED, INCONCLUSIVE = "PASS", "FAIL", "REPORTED", "FLAGGED", "INCONCLUSIVE"


def quantile_higher(values: Sequence[float], q: float) -> float:
    """Empirical quantile, 'higher' rule: the smallest order statistic with at least a share
    ``q`` of the sample at or below it. Never interpolates (a p99 is an observed value)."""
    if not values:
        raise ValueError("quantile of an empty sample")
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return float(ordered[index])


def m1_identity(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """``|W + S - T| <= 1 microsecond`` on every completed row (``w_ms``, ``s_ms``, ``t_ms``).

    A completed row without one of the three values is a violation too: the identity cannot be
    checked on it.
    """
    completed = [r for r in rows if r.get("request_status") == COMPLETED]
    missing = 0
    worst = 0.0
    violations = 0
    for row in completed:
        w, s, t = row.get("w_ms"), row.get("s_ms"), row.get("t_ms")
        if w is None or s is None or t is None:
            missing += 1
            continue
        gap = abs(float(w) + float(s) - float(t))
        worst = max(worst, gap)
        violations += gap > M1_TOLERANCE_MS
    passed = bool(completed) and not missing and not violations
    return {
        "check": "M1",
        "status": PASS if passed else FAIL,
        "completed_rows": len(completed),
        "rows_missing_a_component": missing,
        "violations": int(violations),
        "max_abs_gap_ms": worst,
        "tolerance_ms": M1_TOLERANCE_MS,
        "consequence": None if passed else "run not usable until the cause is found",
    }


def m2_preemptions(preemption_count: int, requests: int) -> dict[str, Any]:
    """Preemptions per run: reported; above 0.1 % of the requests the run is flagged for a
    separate record (the run is kept either way)."""
    if requests <= 0 or preemption_count < 0:
        raise ValueError("requests must be positive and the preemption count non-negative")
    share = preemption_count / requests
    return {
        "check": "M2",
        "status": FLAGGED if share > M2_FLAG_SHARE else REPORTED,
        "preemption_count": int(preemption_count),
        "requests": int(requests),
        "share": share,
        "flag_share": M2_FLAG_SHARE,
    }


def m3_kv_peak(
    samples: Sequence[Mapping[str, Any]] | None, run_seconds: float, *, sampler_off: bool = False
) -> dict[str, Any]:
    """Peak ``kv_cache_usage_perc`` from the out-of-band sampler's rows (``paper1-kv-sample-v1``).

    ``OFF`` for a sampler-off run; ``MISSING`` when no file exists; ``INCOMPLETE`` when fewer
    valid samples than 0.8 x the run's seconds were taken (at 1 Hz); otherwise ``REPORTED``.
    The run is kept in every case.
    """
    if sampler_off:
        return {"check": "M3", "status": "OFF", "samples": 0, "peak_kv_cache_usage_perc": None}
    if samples is None:
        return {"check": "M3", "status": "MISSING", "samples": 0, "peak_kv_cache_usage_perc": None}
    valid = [float(s["kv_cache_usage_perc"]) for s in samples if s.get("kv_cache_usage_perc") is not None]
    failed = sum(1 for s in samples if "error" in s)
    reasons = sorted({str(s["kv_missing_reason"]) for s in samples if s.get("kv_missing_reason")})
    if samples and not valid and reasons:
        # The gauge was never read (absent from /metrics): not computed, never a silent zero.
        return {
            "check": "M3",
            "status": "NOT_COMPUTED",
            "reason": ";".join(reasons),
            "samples": 0,
            "failed_scrapes": failed,
            "run_seconds": float(run_seconds),
            "peak_kv_cache_usage_perc": None,
        }
    expected = max(1.0, float(run_seconds))
    complete = len(valid) >= M3_MIN_SAMPLE_SHARE * expected
    return {
        "check": "M3",
        "status": REPORTED if complete else "INCOMPLETE",
        "samples": len(valid),
        "failed_scrapes": failed,
        "run_seconds": float(run_seconds),
        "sample_share_of_seconds": len(valid) / expected,
        "peak_kv_cache_usage_perc": max(valid) if valid else None,
    }


def generator_lags_ms(
    planned_offsets_s: Sequence[float], send_offsets_s: Sequence[float]
) -> list[float]:
    """Per request: send time minus planned send time, in ms, both measured from the run origin."""
    if len(planned_offsets_s) != len(send_offsets_s):
        raise ValueError("planned and observed offsets differ in length")
    return [1000.0 * (float(sent) - float(planned))
            for planned, sent in zip(planned_offsets_s, send_offsets_s, strict=True)]


def m4_generator_lag(lags_ms: Sequence[float]) -> dict[str, Any]:
    """p99 of the generator lag below 5 ms (applies at rho 0.92 and to every E6 run)."""
    if not lags_ms:
        return {"check": "M4", "status": FAIL, "requests": 0, "reason": "no requests"}
    p99 = quantile_higher(lags_ms, 0.99)
    return {
        "check": "M4",
        "status": PASS if p99 < M4_P99_LIMIT_MS else FAIL,
        "requests": len(lags_ms),
        "p99_lag_ms": p99,
        "max_lag_ms": float(max(lags_ms)),
        "min_lag_ms": float(min(lags_ms)),
        "limit_ms": M4_P99_LIMIT_MS,
        "consequence": None if p99 < M4_P99_LIMIT_MS else "fix the generator before DEV",
    }


def m5_drain(drain_evidence: Mapping[str, Any] | None) -> dict[str, Any]:
    """Drain evidence: ``drained`` true and nothing running or waiting at the origin."""
    if not isinstance(drain_evidence, Mapping):
        return {"check": "M5", "status": FAIL, "reason": "no drain evidence",
                "consequence": "UNSUPPORTED_INITIAL_CONDITION"}
    running = drain_evidence.get("running", drain_evidence.get("active_after_drain"))
    waiting = drain_evidence.get("waiting", drain_evidence.get("waiting_after_drain"))
    ok = (
        drain_evidence.get("drained") is True
        and running is not None and float(running) == 0.0
        and waiting is not None and float(waiting) == 0.0
    )
    return {
        "check": "M5",
        "status": PASS if ok else FAIL,
        "drained": drain_evidence.get("drained"),
        "running": running,
        "waiting": waiting,
        "consequence": None if ok else "UNSUPPORTED_INITIAL_CONDITION",
    }


def m7_cap_fallback(fallback_count: int, completed: int) -> dict[str, Any]:
    """Observations whose output length came from the output-cap fallback (DR-3 R3.10)."""
    if completed < 0 or fallback_count < 0:
        raise ValueError("counts must be non-negative")
    return {
        "check": "M7",
        "status": REPORTED,
        "cap_fallback_count": int(fallback_count),
        "completed": int(completed),
        "share": (fallback_count / completed) if completed else None,
    }


def m8_n_repeatability(
    runs: Mapping[str, Sequence[Mapping[str, Any]]], repeat_subset: Mapping[int, Sequence[str]]
) -> dict[str, Any]:
    """N repeatability on the repeat subset, per MIX1 mark (reported, no gate).

    ``runs`` maps a run id to its completed rows (``prompt_id``, ``l_bin``,
    ``output_tokens_actual``) — runs of one split and generation mode (NATURAL_EOS, temperature
    0). ``repeat_subset`` maps a mark's L bin to the prompt ids of the cell's repeat set. For
    every prompt of the set served by at least two runs, the output lengths of its first
    occurrence in each run are compared: the share of prompts with identical N in all runs, and
    the distribution of ``max N - min N``.
    """
    first_n: dict[int, dict[str, dict[str, int]]] = {}
    for run_id, rows in runs.items():
        seen: set[str] = set()
        for row in rows:
            prompt, mark, n = row.get("prompt_id"), row.get("l_bin"), row.get("output_tokens_actual")
            if prompt is None or mark is None or n is None or prompt in seen:
                continue
            seen.add(prompt)
            if prompt in set(repeat_subset.get(int(mark), ())):
                first_n.setdefault(int(mark), {}).setdefault(prompt, {})[run_id] = int(n)
    per_mark: dict[str, Any] = {}
    for mark in sorted(repeat_subset):
        prompts = first_n.get(int(mark), {})
        compared = {p: v for p, v in prompts.items() if len(v) >= 2}
        ranges = sorted(max(v.values()) - min(v.values()) for v in compared.values())
        identical = sum(1 for r in ranges if r == 0)
        per_mark[str(mark)] = {
            "repeat_prompts": len(repeat_subset[mark]),
            "prompts_served_by_two_or_more_runs": len(compared),
            "identical_n": identical,
            "share_identical_n": (identical / len(compared)) if compared else None,
            "range_n_median": quantile_higher(ranges, 0.5) if ranges else None,
            "range_n_p90": quantile_higher(ranges, 0.9) if ranges else None,
            "range_n_max": ranges[-1] if ranges else None,
        }
    return {"check": "M8", "status": REPORTED, "runs": sorted(runs), "per_mark": per_mark}


def m9_unresolved(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Share of requests that did not complete; above 1 % the run's p99 is a lower bound."""
    total = len(rows)
    if total == 0:
        return {"check": "M9", "status": FAIL, "requests": 0, "reason": "no requests"}
    unresolved = sum(1 for r in rows if r.get("request_status") != COMPLETED)
    share = unresolved / total
    return {
        "check": "M9",
        "status": FLAGGED if share > M9_LOWER_BOUND_SHARE else REPORTED,
        "requests": total,
        "unresolved": unresolved,
        "share": share,
        "p99_is_lower_bound": share > M9_LOWER_BOUND_SHARE,
    }


def sampler_pair(
    lags_on_ms: Sequence[float],
    lags_off_ms: Sequence[float],
    *,
    seed_label: str,
    replications: int = SAMPLER_PAIR_BOOTSTRAP,
) -> dict[str, Any]:
    """Effect of the out-of-band sampler on the p99 generator lag (pilot v4 pair).

    ``lags_on_ms`` are the lags of the first ``len(lags_off_ms)`` attempts of the sampler-on
    run, ``lags_off_ms`` those of the sampler-off run; request ``i`` of both has the same prompt
    and the same planned send time. The statistic is ``p99(on) - p99(off)``; the interval is a
    paired bootstrap over requests (pairs resampled together, 95 % percentile interval, seeded
    from ``seed_label``). ``PASS`` if the upper bound is at most 1 ms, ``FAIL`` if the lower
    bound is above 1 ms, ``INCONCLUSIVE`` otherwise (reported; the sampler stays on).
    """
    if len(lags_on_ms) != len(lags_off_ms) or not lags_on_ms:
        raise ValueError("the pair needs the same positive number of requests on both sides")
    n = len(lags_on_ms)
    point = quantile_higher(lags_on_ms, 0.99) - quantile_higher(lags_off_ms, 0.99)
    rng = random.Random(int.from_bytes(hashlib.sha256(seed_label.encode("utf-8")).digest()[:8], "big"))
    diffs: list[float] = []
    for _ in range(replications):
        picks = [rng.randrange(n) for _ in range(n)]
        diffs.append(
            quantile_higher([lags_on_ms[i] for i in picks], 0.99)
            - quantile_higher([lags_off_ms[i] for i in picks], 0.99)
        )
    lower, upper = quantile_higher(diffs, 0.025), quantile_higher(diffs, 0.975)
    if upper <= SAMPLER_PAIR_LIMIT_MS:
        status = PASS
    elif lower > SAMPLER_PAIR_LIMIT_MS:
        status = FAIL
    else:
        status = INCONCLUSIVE
    return {
        "check": "SAMPLER_PAIR",
        "status": status,
        "requests": n,
        "p99_lag_on_ms": quantile_higher(lags_on_ms, 0.99),
        "p99_lag_off_ms": quantile_higher(lags_off_ms, 0.99),
        "difference_ms": point,
        "interval_95_ms": [lower, upper],
        "limit_ms": SAMPLER_PAIR_LIMIT_MS,
        "bootstrap_replications": replications,
        "consequence": {
            PASS: None,
            FAIL: "the sampler perturbs the generator: sample less often or not at all",
            INCONCLUSIVE: "reported; the sampler stays on",
        }[status],
    }


def run_report(run_id: str, checks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """One run's report: the checks, and whether the run is usable (M1 and M5 decide that)."""
    by_name = {str(c["check"]): dict(c) for c in checks}
    blocking = [name for name in ("M1", "M5") if by_name.get(name, {}).get("status") == FAIL]
    return {
        "schema_version": "paper1-measurement-checks-v4",
        "run_id": run_id,
        "usable": not blocking,
        "blocking_checks": blocking,
        "checks": by_name,
    }
