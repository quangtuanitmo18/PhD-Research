"""Open-loop (E3) completions per run for campaign v4 (signed DR-4 section 6, R4.6-R4.9).

Rule source: ``docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md`` (pinned by
:data:`SIGNED_RECORD_SHA256`). What this module computes from the two long pilot runs:

- R4.6: integrated autocorrelation time tau of the completion-ordered series T by non-overlapping
  batch means; n_eff = n / (2 tau).
- R4.7: for n in :data:`CANDIDATE_N`, the 95 % relative half-width of the within-run p99 of T by a
  moving-block bootstrap of the pilot long run (block length ceil(2 tau), :data:`K_DRAWS` draws of
  length n, p99 by Hyndman-Fan type 7, (q0.975 - q0.025) / 2 over the pilot p99). A load without
  a long pilot run uses the nearest pilot load at or above it.
- R4.8: per load, n = the smallest candidate with half-width <= 10 %, never below the floor.
  The floors are those of the sample-size record (``docs/decisions/2026-12-04-paper1-main-sample-size-draft.md``
  section 4 B1, pinned by :data:`SAMPLE_SIZE_RECORD_SHA256`), which replace the floor clauses of
  DR-4 R4.8 and of addendum rules 1, 3 and 6: 1 000 at 0.20, 0.40 and 0.60; 5 000 at 0.75 (no
  longer a tail cell); 2 000 at 0.85; 10 000 at 0.92, the only E3 tail cell.
- Rule 7 of the addendum: at 0.85 and 0.92 the pair selected by R4.8b replaces the R4.8 value,
  the total counts the actual seeds, and a split under the cap returns both loads to six seeds.
- R4.8b: at 0.85 and 0.92, the projected per-seed t half-width t_{0.975; s-1} SE_run / sqrt(s) for
  s in {6, 8}, SE_run being the bootstrap standard deviation of the p99 over the pilot p99.
- Cap: total E3 <= 220 000. DR-4 R4.9 option (a) is replaced by rule 6 of the signed addendum
  (see :func:`allocate`): under the cap, completions go first to 0.85 and 0.92, the loads whose
  p99 decides H1 and H2.

R4.6 batch length (signed note ``docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md``,
pinned by :data:`BATCH_NOTE_SHA256`): tau is estimated with batch lengths floor(n^(1/2)) and
floor(n^(2/3)); the larger value is used and both are reported; if the long-batch value exceeds
1.5 times the short-batch value the run is flagged ``TAU_UNSTABLE``. What a flag does to n is
fixed by the signed addendum ``docs/decisions/2026-11-15-paper1-dr4-r46-allocation-addendum.md``
(pinned by :data:`ALLOCATION_ADDENDUM_SHA256`; see :func:`allocate`): flagged source at 0.75 ->
the loads 0.20-0.75 stay at their floors. Flagged source at 0.92: addendum rules 2 and 7 are
replaced by sample-size record section 4 B2 -> 0.85 and 0.92 take 8 seeds x 10 333 (reserve seeds
103 and 107 activated), the loads below are lowered to their floors as far as the cap needs, and
the remainder under the cap is not used (never split).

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
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Final

from analysis.main.uncertainty import hyndman_fan_type7_quantile, student_t_quantile

RULES_RECORD: Final = "docs/decisions/2026-11-14-paper1-dr4-campaign-v4.md"
SIGNED_RECORD_SHA256: Final = "4f9d61c9b15cbd3d592804924cbd22443fc5c7f0881d6d6a13f31a619fcc4d44"
BATCH_NOTE: Final = "docs/decisions/2026-11-15-paper1-dr4-r46-batch-length-note.md"
BATCH_NOTE_SHA256: Final = "b98fdca529b5b2d3b87c1eeb2d3d9eb4781fea94082a84357110d1fc267f0d64"
ALLOCATION_ADDENDUM: Final = "docs/decisions/2026-11-15-paper1-dr4-r46-allocation-addendum.md"
ALLOCATION_ADDENDUM_SHA256: Final = "51ee68d9d4ed3806a0474fec8f96d36189abe85ab62acdeb8121da8c2aa5ecbc"
HELD_AT_FLOOR: Final = "HELD_AT_FLOOR_TAU_UNSTABLE"
TAU_UNSTABLE_RATIO: Final = 1.5
TAU_UNSTABLE: Final = "TAU_UNSTABLE"
SCHEMA: Final = "p1-sample-sizes-open-loop-v4"
CANDIDATE_N: Final = (2000, 5000, 10000, 20000)
TARGET_HALF_WIDTH: Final = 0.10
K_DRAWS: Final = 2000
SEED: Final = 20261114
E3_LOADS: Final = (0.20, 0.40, 0.60, 0.75, 0.85, 0.92)
SAMPLE_SIZE_RECORD: Final = "docs/decisions/2026-12-04-paper1-main-sample-size-draft.md"
SAMPLE_SIZE_RECORD_SHA256: Final = "3933d6e756e7b9c611a9be027e42a4061bc74969baffec102503bb178e2c1c97"
# sample-size record 2026-12-04 §4 B1: ordinary floor 1 000 at 0.20-0.60, 2 000 elsewhere;
# 0.75 leaves the tail cells (floor 5 000); 0.92 is the only E3 tail cell (10 000)
FLOORS_BY_LOAD: Final[Mapping[float, int]] = {0.20: 1000, 0.40: 1000, 0.60: 1000, 0.75: 5000, 0.85: 2000, 0.92: 10000}
TAIL_LOADS: Final = (0.92,)
TAIL_GROUP_LOAD: Final = 0.75  # rule 6 step (ii): the load below the top pair lowered after 0.20-0.60
FINAL_SEEDS: Final = 6
FINAL_SEED_IDS: Final = (11, 29, 47, 83, 89, 97)
RESERVE_SEED_IDS: Final = (103, 107)
# sample-size record 2026-12-04 §4 B2: TAU_UNSTABLE at 0.92 -> 0.85 and 0.92 take 8 seeds x 10 333
B2_SEEDS: Final = 8
B2_N_PER_RUN: Final = 10_333
B2_FLAG: Final = "B2_EIGHT_SEEDS_AT_0_85_AND_0_92"
# sample-size record 2026-12-04 §5: the declarations written before FINAL
DECLARATIONS_BEFORE_FINAL: Final = (
    {"id": "TAU_UNSTABLE_AT_TOP_LOAD",
     "statement": "the pilot tau at 0.92 is unstable in both pilots"},
    {"id": "P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE",
     "statement": "p99 at 0.92 may come out INCONCLUSIVE",
     "planning_half_width_l1_e_p99_at_0_92": 0.195, "seeds": 8},
    {"id": "H2_AT_0_85_MAY_BE_REJECTED_FOR_PRECISION",
     "statement": "if the interval of the H2 contrast at 0.85 contains 0, the paper reports the "
                  "interval and this planning half-width; there is no design change",
     "planning_half_width_h2_at_0_85": 0.044, "seeds": 8},
    {"id": "WINDOWED_MEAN_WAIT_FIGURE_AT_0_92",
     "statement": "one descriptive figure at 0.92: windowed mean waiting time against time, "
                  "measured and each model on the same schedule",
     "placement": "reproducibility package unless A-1 is amended"},
)
RESERVE_SEED_LOADS: Final = (0.85, 0.92)
SEED_OPTIONS: Final = (6, 8)
E3_TOTAL_CAP: Final = 220000
P99: Final = 0.99


def check_rules_record(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != SIGNED_RECORD_SHA256:
        raise ValueError(f"{path}: SHA-256 {digest} is not the signed DR-4 {SIGNED_RECORD_SHA256}")
    return digest


def check_allocation_addendum(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != ALLOCATION_ADDENDUM_SHA256:
        raise ValueError(
            f"{path}: SHA-256 {digest} is not the signed R4.6 addendum {ALLOCATION_ADDENDUM_SHA256}"
        )
    return digest


def check_sample_size_record(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != SAMPLE_SIZE_RECORD_SHA256:
        raise ValueError(
            f"{path}: SHA-256 {digest} is not the signed sample-size record {SAMPLE_SIZE_RECORD_SHA256}"
        )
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
    """Per-run floor of an E3 load (sample-size record 2026-12-04 §4 B1)."""
    for known, floor in FLOORS_BY_LOAD.items():
        if abs(load - known) < 1e-9:
            return floor
    raise ValueError(f"load {load} is not an E3 load {E3_LOADS}")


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


def allocate(
    chosen: Mapping[float, int],
    *,
    unstable_pilot_loads: Sequence[float] = (),
    pilot_loads: Sequence[float] = (0.75, 0.92),
    seeds: int = FINAL_SEEDS,
    seed_choices: Mapping[float, tuple[int, int]] | None = None,
) -> dict[str, object]:
    """Final n and number of seeds per load under the cap (signed R4.6 addendum; replaces DR-4
    R4.9 option a).

    ``seed_choices`` maps 0.85 / 0.92 to the pair (seeds, n) selected by the R4.8b rule; such a
    pair replaces the R4.8 value and the total counts the actual seeds (rule 7). When the
    remainder has to be split, both loads return to six seeds.

    In this order:
    1. a load of 0.20-0.75 whose tau source is ``TAU_UNSTABLE`` is held at its floor (rule 1);
    2. if the tau source of 0.92 is ``TAU_UNSTABLE``, 0.85 and 0.92 split the per-run remainder
       R = (cap - total of the loads 0.20-0.75) / seeds, after lowering 0.20-0.60 and then 0.75
       to their floors if R cannot cover the two floors (rules 2-3);
    3. otherwise, if the total exceeds the cap (rule 6): 0.20-0.60 go to their floors; if still
       exceeded, 0.75 goes to its floor; if still exceeded, 0.85 and 0.92 split R.
    A split gives each floor(R / 2); if that is below the 0.92 floor, 0.92 takes its floor and
    0.85 the rest. The floors total 120 000, below the cap, so a result always exists and 0.92
    is never below its tail floor.

    Step 2 is replaced by sample-size record 2026-12-04 section 4 B2: if the tau source of 0.92 is
    ``TAU_UNSTABLE``, 0.85 and 0.92 take :data:`B2_SEEDS` seeds x :data:`B2_N_PER_RUN` (any
    ``seed_choices`` are ignored), 0.20-0.60 and then 0.75 go to their floors only while the total
    exceeds the cap (B1 floors with B2: 213 328), and the remainder under the cap is not used.
    """
    out = {load: int(n) for load, n in chosen.items()}
    flags: list[str] = []
    unstable = {source_load(u, pilot_loads) for u in unstable_pilot_loads}
    top = max(out)
    pair = [load for load in sorted(out) if source_load(load, pilot_loads) == source_load(top, pilot_loads)]
    lower = [load for load in sorted(out) if load not in pair]
    # groups by load, not by floor (B1: 0.75 is no longer a tail cell but is still lowered second)
    low_group = [load for load in lower if load < TAIL_GROUP_LOAD - 1e-9]
    tail_group = [load for load in lower if load not in low_group]
    held = [load for load in lower if source_load(load, pilot_loads) in unstable]
    for load in held:
        out[load] = floor_for(load)
    seeds_by_load = dict.fromkeys(out, seeds)
    for load, (n_seeds, n_runs) in (seed_choices or {}).items():
        if load not in pair or load not in RESERVE_SEED_LOADS:
            raise ValueError(f"an R4.8b pair is allowed only at {RESERVE_SEED_LOADS}, got load {load}")
        if n_seeds not in SEED_OPTIONS or n_runs < floor_for(load):
            raise ValueError(f"invalid R4.8b pair at load {load}: seeds={n_seeds}, n={n_runs}")
        out[load] = int(n_runs)
        seeds_by_load[load] = int(n_seeds)
    def remainder() -> int:
        return (E3_TOTAL_CAP - seeds * sum(out[load] for load in lower)) // seeds

    def total() -> int:
        return sum(seeds_by_load[load] * out[load] for load in out)

    def lower_until(done: Callable[[], bool]) -> None:
        for group, flag in ((low_group, "LOW_LOADS_LOWERED_TO_FLOOR"),
                            (tail_group, "TAIL_LOAD_BELOW_TOP_LOWERED_TO_FLOOR")):
            if done():
                return
            for load in group:
                out[load] = floor_for(load)
            flags.append(flag)

    def split() -> None:
        r_per_run = remainder()
        half = r_per_run // 2
        n_top = max(floor_for(top), half)
        rest = (r_per_run - n_top) if n_top > half else half
        partners = [load for load in pair if load != top]
        for load in partners:
            out[load] = rest // len(partners)
        out[top] = n_top
        for load in pair:
            seeds_by_load[load] = seeds  # rule 7: a split returns both loads to six seeds
        flags.append("REMAINDER_SPLIT_BETWEEN_0_85_AND_0_92")
        flags.append("P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE")

    split_done = False
    b2_applied = False
    if source_load(top, pilot_loads) in unstable:
        # sample-size record 2026-12-04 §4 B2 replaces addendum rules 2 and 7: never split
        flags.append("TAU_UNSTABLE_AT_TOP_LOAD")
        for load in pair:
            out[load] = B2_N_PER_RUN
            seeds_by_load[load] = B2_SEEDS
        flags.append(B2_FLAG)
        lower_until(lambda: total() <= E3_TOTAL_CAP)
        flags.append("P99_AT_TOP_LOAD_MAY_BE_INCONCLUSIVE")
        b2_applied = True
    elif total() > E3_TOTAL_CAP:
        flags.append("CAP_RULE_6_APPLIED")
        lower_until(lambda: total() <= E3_TOTAL_CAP)
        if total() > E3_TOTAL_CAP:
            split()
            split_done = True
    return {
        "n_by_load": out,
        "seeds_by_load": seeds_by_load,
        "total_completions": total(),
        "cap": E3_TOTAL_CAP,
        "remainder_unused": E3_TOTAL_CAP - total(),
        "seed_ids_by_load": {
            load: FINAL_SEED_IDS + (RESERVE_SEED_IDS if seeds_by_load[load] == B2_SEEDS else ())
            for load in out
        },
        "held_at_floor_tau_unstable": held,
        "r4_8b_applicable_at": (
            [] if split_done or b2_applied else [load for load in RESERVE_SEED_LOADS if load in out]
        ),
        "flags": flags,
    }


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
    seed_choices: dict[float, tuple[int, int]] = {}
    for load in RESERVE_SEED_LOADS:
        pick = per_load[f"{load:g}"]["r4_8b"]["r4_8b_rule_choice"]  # type: ignore[index]
        if pick is not None:
            seed_choices[load] = (int(pick["seeds"]), int(pick["n"]))
    allocation = allocate(
        chosen,
        unstable_pilot_loads=[load for load, v in iact.items() if TAU_UNSTABLE in v["flags"]],  # type: ignore[operator]
        pilot_loads=list(pilot_runs),
        seed_choices=seed_choices,
    )
    for load in E3_LOADS:
        entry: dict[str, object] = per_load[f"{load:g}"]  # type: ignore[assignment]
        entry["n_final"] = allocation["n_by_load"][load]  # type: ignore[index]
        entry["seeds_final"] = allocation["seeds_by_load"][load]  # type: ignore[index]
        entry["allocation_flags"] = (
            [HELD_AT_FLOOR] if load in allocation["held_at_floor_tau_unstable"] else []  # type: ignore[operator]
        )
        if load in RESERVE_SEED_LOADS and load not in allocation["r4_8b_applicable_at"]:  # type: ignore[operator]
            reason = (
                "sample-size record B2: 8 seeds x 10 333 at 0.85 and 0.92 (replaces addendum rules 2 and 7)"
                if B2_FLAG in allocation["flags"]  # type: ignore[operator]
                else "remainder split under the cap (addendum rule 6)"
            )
            entry["r4_8b"] = {"applied": False, "reason": reason}
    return {
        "schema": SCHEMA, "rules_record": RULES_RECORD, "rules_record_sha256": SIGNED_RECORD_SHA256,
        "iact": {f"{load:g}": v for load, v in iact.items()}, "per_load": per_load,
        "batch_note": BATCH_NOTE, "batch_note_sha256": BATCH_NOTE_SHA256,
        "allocation_addendum": ALLOCATION_ADDENDUM,
        "allocation_addendum_sha256": ALLOCATION_ADDENDUM_SHA256,
        "sample_size_record": SAMPLE_SIZE_RECORD,
        "sample_size_record_sha256": SAMPLE_SIZE_RECORD_SHA256,
        "declarations_before_final": [dict(d) for d in DECLARATIONS_BEFORE_FINAL],
        "cap": allocation,
        "final_e3_sizes": final_e3_sizes_record(allocation),
    }


E3_FINAL_SIZES_SCHEMA: Final = "p1-e3-final-sizes-v1"


def cell_id_for(load: float) -> str:
    """E3 cell id of a nominal load in the campaign v4 contract (0.85 -> ``RHO085``)."""
    return f"RHO{round(load * 100):03d}"


def final_e3_sizes_record(allocation: Mapping[str, object]) -> dict[str, object]:
    """The machine-readable record that the v4 contract binds by SHA-256 (S6 decision Q2):
    completions per run and number of seeds for every E3 cell. ``collect`` refuses a FINAL
    config whose E3 cells differ from it."""
    n_by_load: Mapping[float, int] = allocation["n_by_load"]  # type: ignore[assignment]
    seeds_by_load: Mapping[float, int] = allocation["seeds_by_load"]  # type: ignore[assignment]
    return {
        "schema": E3_FINAL_SIZES_SCHEMA,
        "n_by_cell": {cell_id_for(load): int(n) for load, n in sorted(n_by_load.items())},
        "seeds_by_cell": {cell_id_for(load): int(s) for load, s in sorted(seeds_by_load.items())},
        "total_completions": int(allocation["total_completions"]),  # type: ignore[call-overload]
        "cap": E3_TOTAL_CAP,
    }


def write_final_e3_sizes_record(body: Mapping[str, object], path: Path) -> str:
    """Write the record as canonical JSON (sorted keys, one trailing newline); returns its SHA-256."""
    import json

    data = (json.dumps(body["final_e3_sizes"], sort_keys=True, indent=2) + "\n").encode("utf-8")
    path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()
