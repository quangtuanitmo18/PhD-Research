"""Open-loop (E3) completions per run for campaign v4 (signed DR-4 section 6, R4.6-R4.9).

Rule source: ``docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md`` (pinned by
:data:`SIGNED_RECORD_SHA256`). What this module computes from the two long pilot runs:

- R4.6: integrated autocorrelation time tau of the completion-ordered series T by non-overlapping
  batch means; n_eff = n / (2 tau).
- R4.7: for n in :data:`CANDIDATE_N`, the 95 % relative half-width of the within-run p99 of T by a
  moving-block bootstrap of the pilot long run (block length ceil(2 tau), :data:`K_DRAWS` draws of
  length n, p99 by Hyndman-Fan type 7, (q0.975 - q0.025) / 2 over the pilot p99). A load without
  a long pilot run uses the nearest pilot load at or above it.
- R4.8: per load, n = the smallest candidate with half-width <= 10 %, never below the floor
  (10 000 in the tail cells 0.75 and 0.92, 2 000 elsewhere).
- R4.8b: at 0.85 and 0.92, the projected per-seed t half-width t_{0.975; s-1} SE_run / sqrt(s) for
  s in {6, 8}, SE_run being the bootstrap standard deviation of the p99 over the pilot p99.
- R4.9 (option a): total E3 <= 220 000; if exceeded, the lower loads keep their n and 0.92 gets
  the remainder, with the declaration that p99 at 0.92 may come out INCONCLUSIVE.

R4.6 batch length (signed note ``docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md``,
pinned by :data:`BATCH_NOTE_SHA256`): tau is estimated with batch lengths floor(n^(1/2)) and
floor(n^(2/3)); the larger value is used and both are reported; if the long-batch value exceeds
1.5 times the short-batch value the run is flagged ``TAU_UNSTABLE``, and when the run that
supplies tau for the load 0.92 is flagged, 0.92 takes the remainder under the cap (R4.9 option a).

Interpretations fixed here (not stated in the records): each batch-means value is half the ratio
batch_length * var(batch means) / var(series), floored at 0.5 (an uncorrelated series);
floor(n^(2/3)) is the integer cube root of n^2; a bootstrap block starts at a uniformly drawn index and does not wrap; when no candidate
meets 10 % the largest candidate is listed with the flag ``TARGET_NOT_MET``; R4.8b is reported as
the R4.8b rule choice (the smallest total s * n whose projected t half-width is <= 10 % with n at
or above the floor; ties to the smaller number of seeds); the sample-size record signed after
the pilot (R4.11) transcribes it, with no discretion after the pilot data are seen. Pure Python. The input is pilot data only; nothing here reads FINAL.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Final

from analysis.main.uncertainty import hyndman_fan_type7_quantile, student_t_quantile

RULES_RECORD: Final = "docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md"
SIGNED_RECORD_SHA256: Final = "4f9d61c9b15cbd3d592804924cbd22443fc5c7f0881d6d6a13f31a619fcc4d44"
BATCH_NOTE: Final = "docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md"
BATCH_NOTE_SHA256: Final = "b98fdca529b5b2d3b87c1eeb2d3d9eb4781fea94082a84357110d1fc267f0d64"
TAU_UNSTABLE_RATIO: Final = 1.5
TAU_UNSTABLE: Final = "TAU_UNSTABLE"
TOP_LOAD: Final = 0.92
SCHEMA: Final = "p1-sample-sizes-open-loop-v4"
CANDIDATE_N: Final = (2000, 5000, 10000, 20000)
TARGET_HALF_WIDTH: Final = 0.10
K_DRAWS: Final = 2000
SEED: Final = 20261114
E3_LOADS: Final = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)
TAIL_LOADS: Final = (0.75, 0.92)
FLOOR_TAIL: Final = 10000
FLOOR_OTHER: Final = 2000
FINAL_SEEDS: Final = 6
RESERVE_SEED_LOADS: Final = (0.85, 0.92)
SEED_OPTIONS: Final = (6, 8)
E3_TOTAL_CAP: Final = 220000
P99: Final = 0.99


def check_rules_record(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != SIGNED_RECORD_SHA256:
        raise ValueError(f"{path}: SHA-256 {digest} is not the signed DR-4 {SIGNED_RECORD_SHA256}")
    return digest


def check_batch_note(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != BATCH_NOTE_SHA256:
        raise ValueError(f"{path}: SHA-256 {digest} is not the signed R4.6 note {BATCH_NOTE_SHA256}")
    return digest


def _variance(values: Sequence[float]) -> float:
    mean = math.fsum(values) / len(values)
    return math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1)


def _icbrt_floor(value: int) -> int:
    root = round(value ** (1.0 / 3.0))
    while root**3 > value:
        root -= 1
    while (root + 1) ** 3 <= value:
        root += 1
    return root


def batch_lengths(n: int) -> tuple[int, int]:
    """(floor(n^(1/2)), floor(n^(2/3))), exact in integers."""
    return math.isqrt(n), _icbrt_floor(n * n)


def _tau_at(values: Sequence[float], var: float, batch: int) -> tuple[float, int]:
    n_batches = len(values) // batch
    if n_batches < 2:
        raise ValueError(f"batch length {batch} leaves fewer than two batches")
    used = values[: batch * n_batches]
    means = [math.fsum(used[i * batch:(i + 1) * batch]) / batch for i in range(n_batches)]
    return max(0.5, 0.5 * batch * _variance(means) / var), n_batches


def iact_batch_means(series: Sequence[float]) -> dict[str, object]:
    """R4.6 with the signed batch-length note: tau = max over two batch lengths; n_eff = n / (2 tau)."""
    n = len(series)
    if n < 100:
        raise ValueError(f"IACT needs at least 100 observations, got {n}")
    values = [float(v) for v in series]
    if any(not math.isfinite(v) for v in values):
        raise ValueError("series must be finite")
    var = _variance(values)
    if var <= 0.0:
        raise ValueError("series is constant; IACT is undefined")
    short_len, long_len = batch_lengths(n)
    tau_short, n_short = _tau_at(values, var, short_len)
    tau_long, n_long = _tau_at(values, var, long_len)
    tau = max(tau_short, tau_long)
    flags = [TAU_UNSTABLE] if tau_long > TAU_UNSTABLE_RATIO * tau_short else []
    return {
        "tau": tau, "tau_short_batch": tau_short, "tau_long_batch": tau_long,
        "batch_length_short": short_len, "batch_length_long": long_len,
        "n_batches_short": n_short, "n_batches_long": n_long,
        "ratio_long_to_short": tau_long / tau_short, "flags": flags,
        "n": n, "n_eff": n / (2.0 * tau),
    }


def projected_half_width(
    series: Sequence[float], n: int, tau: float, *, draws: int = K_DRAWS, label: str = "",
) -> dict[str, float]:
    """R4.7: moving-block bootstrap projection for runs of length ``n``."""
    values = [float(v) for v in series]
    block = max(1, math.ceil(2.0 * tau))
    if block > len(values):
        raise ValueError(f"block length {block} exceeds the pilot run length {len(values)}")
    pilot_p99 = hyndman_fan_type7_quantile(values, P99)
    if pilot_p99 <= 0.0:
        raise ValueError("pilot p99 must be positive")
    rng = random.Random(f"{SEED}|{label}|{n}|{block}")
    last_start = len(values) - block
    estimates: list[float] = []
    for _ in range(draws):
        sample: list[float] = []
        while len(sample) < n:
            start = rng.randint(0, last_start)
            sample.extend(values[start:start + block])
        estimates.append(hyndman_fan_type7_quantile(sample[:n], P99))
    half = (hyndman_fan_type7_quantile(estimates, 0.975) - hyndman_fan_type7_quantile(estimates, 0.025)) / 2.0
    return {"n": float(n), "block_length": float(block), "pilot_p99": pilot_p99,
            "relative_half_width": half / pilot_p99,
            "relative_se_run": math.sqrt(_variance(estimates)) / pilot_p99}


def source_load(load: float, pilot_loads: Sequence[float]) -> float:
    """R4.7: the pilot load at or above ``load`` that is nearest to it."""
    at_or_above = sorted(p for p in pilot_loads if p >= load - 1e-12)
    if not at_or_above:
        raise ValueError(f"no pilot long run at or above load {load}")
    return at_or_above[0]


def floor_for(load: float) -> int:
    return FLOOR_TAIL if any(abs(load - t) < 1e-9 for t in TAIL_LOADS) else FLOOR_OTHER


def choose_n(load: float, projection: Mapping[int, Mapping[str, float]]) -> dict[str, object]:
    """R4.8: smallest candidate meeting the target, never below the floor."""
    floor = floor_for(load)
    meeting = [n for n in sorted(projection) if projection[n]["relative_half_width"] <= TARGET_HALF_WIDTH]
    flags: list[str] = []
    if meeting:
        n = meeting[0]
    else:
        n = max(projection)
        flags.append("TARGET_NOT_MET")
    if n < floor:
        n = floor
        flags.append("RAISED_TO_FLOOR")
    return {"n": n, "floor": floor, "flags": flags}


def seed_option(load: float, projection: Mapping[int, Mapping[str, float]]) -> dict[str, object] | None:
    """R4.8b rule choice: the smallest total s * n whose projected per-seed t half-width is
    within the target (n at or above the floor; ties to fewer seeds). ``None`` when no entry of
    the table meets the target: then R4.8 with six seeds stands."""
    floor = floor_for(load)
    table: list[dict[str, float]] = []
    for seeds in SEED_OPTIONS:
        t_val = student_t_quantile(0.975, seeds - 1)
        for n in sorted(projection):
            half = t_val * projection[n]["relative_se_run"] / math.sqrt(seeds)
            table.append({"seeds": float(seeds), "n": float(n), "total": float(seeds * n),
                          "t_half_width": half})
    ok = [row for row in table if row["t_half_width"] <= TARGET_HALF_WIDTH and row["n"] >= floor]
    best = min(ok, key=lambda r: (r["total"], r["seeds"])) if ok else None
    return {"table": table, "r4_8b_rule_choice": best}


def apply_cap(
    chosen: Mapping[float, int], *, seeds: int = FINAL_SEEDS, tau_unstable_at_top: bool = False,
) -> dict[str, object]:
    """R4.9 option (a): lower loads keep their n; 0.92 gets what is left under the cap.

    The same allocation applies when the run that supplies tau for 0.92 is ``TAU_UNSTABLE``
    (signed R4.6 note, rule 4), whatever the R4.8 value at 0.92 was.
    """
    total = sum(n * seeds for n in chosen.values())
    out = {load: int(n) for load, n in chosen.items()}
    flags: list[str] = []
    if tau_unstable_at_top:
        flags.append("TAU_UNSTABLE_AT_TOP_LOAD")
    if total > E3_TOTAL_CAP or tau_unstable_at_top:
        top = max(out)
        others = sum(n * seeds for load, n in out.items() if load != top)
        remainder = (E3_TOTAL_CAP - others) // seeds
        if remainder <= 0:
            raise ValueError("the loads below the highest already exceed the E3 cap")
        out[top] = remainder
        if remainder < floor_for(top):
            # As signed, 0.92 takes what is left; below the tail floor its p99 will carry
            # INSUFFICIENT_COMPLETIONS and come out INCONCLUSIVE. Reported, not repaired here.
            flags.append("TOP_LOAD_BELOW_TAIL_FLOOR")
        flags.append("R4_9A_APPLIED_P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE")
        total = sum(n * seeds for n in out.values())
    return {"n_by_load": out, "total_completions": total, "cap": E3_TOTAL_CAP, "flags": flags}


def compute(pilot_runs: Mapping[float, Sequence[float]], *, draws: int = K_DRAWS) -> dict[str, object]:
    """Full rule from the pilot long runs ``{rho_nom: completion-ordered T}``."""
    if not pilot_runs:
        raise ValueError("no pilot long runs")
    iact = {load: iact_batch_means(series) for load, series in pilot_runs.items()}
    per_load: dict[str, object] = {}
    chosen: dict[float, int] = {}
    for load in E3_LOADS:
        src = source_load(load, list(pilot_runs))
        projection = {
            n: projected_half_width(pilot_runs[src], n, float(iact[src]["tau"]), draws=draws, label=f"{src:g}")  # type: ignore[arg-type]
            for n in CANDIDATE_N
        }
        choice = choose_n(load, projection)
        chosen[load] = int(choice["n"])  # type: ignore[call-overload]
        per_load[f"{load:g}"] = {
            "source_pilot_load": src, "tau": iact[src]["tau"], "tau_flags": iact[src]["flags"], "projection": {str(n): p for n, p in projection.items()},
            "choice": choice,
            "r4_8b": seed_option(load, projection) if load in RESERVE_SEED_LOADS else None,
        }
    return {
        "schema": SCHEMA, "rules_record": RULES_RECORD, "rules_record_sha256": SIGNED_RECORD_SHA256,
        "iact": {f"{load:g}": v for load, v in iact.items()}, "per_load": per_load,
        "batch_note": BATCH_NOTE, "batch_note_sha256": BATCH_NOTE_SHA256,
        "cap": apply_cap(
            chosen,
            tau_unstable_at_top=TAU_UNSTABLE in iact[source_load(TOP_LOAD, list(pilot_runs))]["flags"],  # type: ignore[operator]
        ),
    }
