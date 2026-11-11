from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

# ---------------------------------------------------------------------------
# Section 6 Analytical Oracles
# ---------------------------------------------------------------------------

LN01_MEAN_S: float = math.exp(0.5)
LN01_SECOND_MOMENT_S2: float = math.exp(2.0)
LN01_VARIANCE_S2: float = math.exp(1.0) * (math.exp(1.0) - 1.0)
LN01_SCV: float = math.exp(1.0) - 1.0
LN01_MEDIAN_S: float = 1.0
LN01_P_SIGMA1: float = 0.5 * (1.0 + math.erf(1.0 / math.sqrt(2.0)))
LN01_Q_SIGMA1_S: float = math.exp(1.0)

GAMMA_2_3_MEAN_S: float = 6.0
GAMMA_2_3_SECOND_MOMENT_S2: float = 54.0
GAMMA_2_3_VARIANCE_S2: float = 18.0
GAMMA_2_3_SCV: float = 0.5

WEIBULL_2_1_MEAN_S: float = math.sqrt(math.pi) / 2.0
WEIBULL_2_1_SECOND_MOMENT_S2: float = 1.0
WEIBULL_2_1_VARIANCE_S2: float = 1.0 - (math.pi / 4.0)
WEIBULL_2_1_SCV: float = (4.0 / math.pi) - 1.0
WEIBULL_2_1_MEDIAN_S: float = math.sqrt(math.log(2.0))

WEIBULL_05_1_MEAN_S: float = 2.0
WEIBULL_05_1_SECOND_MOMENT_S2: float = 24.0
WEIBULL_05_1_VARIANCE_S2: float = 20.0
WEIBULL_05_1_SCV: float = 5.0
WEIBULL_05_1_MEDIAN_S: float = (math.log(2.0)) ** 2

EMPIRICAL_126_SUPPORT: tuple[float, ...] = (1.0, 2.0, 6.0)
EMPIRICAL_126_PROBS: tuple[float, ...] = (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
EMPIRICAL_126_MEAN_S: float = 3.0
EMPIRICAL_126_SECOND_MOMENT_S2: float = 41.0 / 3.0
EMPIRICAL_126_VARIANCE_S2: float = 14.0 / 3.0
EMPIRICAL_126_SCV: float = 14.0 / 27.0
EMPIRICAL_126_MEDIAN_S: float = 2.0

MIXTURE_13_MEAN_S: float = 2.5
MIXTURE_13_SECOND_MOMENT_S2: float = 7.0
MIXTURE_13_VARIANCE_S2: float = 0.75
MIXTURE_13_SCV: float = 0.12

MG1_ORACLE_LAMBDA_RPS: float = 0.2
MG1_ORACLE_MEAN_SERVICE_S: float = 2.0
MG1_ORACLE_SECOND_MOMENT_S2: float = 6.0
MG1_ORACLE_RHO: float = 0.4
MG1_ORACLE_MEAN_WAIT_S: float = 1.0
MG1_ORACLE_MEAN_TOTAL_S: float = 3.0
MG1_ORACLE_MEAN_QUEUE_LEN: float = 0.2
MG1_ORACLE_MEAN_SYSTEM_LEN: float = 0.6

MM1_ORACLE_LAMBDA_RPS: float = 0.5
MM1_ORACLE_MU_RPS: float = 1.0
MM1_ORACLE_RHO: float = 0.5
MM1_ORACLE_MEAN_WAIT_S: float = 1.0
MM1_ORACLE_MEAN_TOTAL_S: float = 2.0
MM1_ORACLE_P95_TOTAL_S: float = 2.0 * math.log(20.0)
MM1_ORACLE_P99_TOTAL_S: float = 2.0 * math.log(100.0)

MD1_ORACLE_LAMBDA_RPS: float = 0.5
MD1_ORACLE_SERVICE_S: float = 1.0
MD1_ORACLE_RHO: float = 0.5
MD1_ORACLE_MEAN_WAIT_S: float = 0.5
MD1_ORACLE_MEAN_TOTAL_S: float = 1.5

MM2_ORACLE_K: int = 2
MM2_ORACLE_LAMBDA_RPS: float = 1.0
MM2_ORACLE_MU_RPS: float = 1.0
MM2_ORACLE_RHO: float = 0.5
MM2_ORACLE_PROB_WAIT: float = 1.0 / 3.0
MM2_ORACLE_MEAN_WAIT_S: float = 1.0 / 3.0
MM2_ORACLE_MEAN_TOTAL_S: float = 4.0 / 3.0

PK_MD1_WAIT_S: float = 3.0 / 14.0
PK_MD1_TOTAL_S: float = 17.0 / 14.0
PK_MM1_WAIT_S: float = 3.0 / 7.0
PK_MM1_TOTAL_S: float = 10.0 / 7.0
PK_MG1_WAIT_S: float = 4.0 / 3.0
PK_MG1_TOTAL_S: float = 10.0 / 3.0

MM1_RHO05_MEAN_WAIT_S: float = MM1_ORACLE_MEAN_WAIT_S
MM1_RHO05_MEAN_TOTAL_S: float = MM1_ORACLE_MEAN_TOTAL_S
MM2_RHO05_MEAN_WAIT_S: float = MM2_ORACLE_MEAN_WAIT_S
MM2_RHO05_MEAN_TOTAL_S: float = MM2_ORACLE_MEAN_TOTAL_S


# ---------------------------------------------------------------------------
# Statistical & Batch-Means Helpers (§6.4, §6.5)
# ---------------------------------------------------------------------------


def batch_means_se(values: Sequence[float], n_batches: int = 20) -> float:
    """Compute standard error of the mean across n_batches contiguous non-overlapping batches."""
    if n_batches < 2:
        raise ValueError("n_batches must be >= 2")
    n_total = len(values)
    if n_total < n_batches:
        raise ValueError(f"need at least {n_batches} observations, got {n_total}")
    batch_size = n_total // n_batches
    batch_means: list[float] = []
    for b in range(n_batches):
        start = b * batch_size
        end = start + batch_size
        chunk = values[start:end]
        batch_means.append(math.fsum(chunk) / len(chunk))
    grand_mean = math.fsum(batch_means) / n_batches
    sample_var = math.fsum((bm - grand_mean) ** 2 for bm in batch_means) / (n_batches - 1)
    return math.sqrt(sample_var / n_batches)


def one_sample_ks_statistic(
    samples: Sequence[float],
    cdf_fn: Callable[[float], float],
) -> float:
    """Compute exact two-sided one-sample Kolmogorov-Smirnov statistic D_N."""
    if not samples:
        raise ValueError("samples must not be empty")
    sorted_vals = sorted(float(x) for x in samples)
    n = len(sorted_vals)
    d_max = 0.0
    for idx, x_val in enumerate(sorted_vals):
        f_x = min(1.0, max(0.0, float(cdf_fn(x_val))))
        emp_before = idx / n
        emp_after = (idx + 1) / n
        d_max = max(d_max, abs(emp_before - f_x), abs(emp_after - f_x))
    return d_max


def discrete_chi_square_statistic(
    samples: Sequence[float],
    support: Sequence[float],
    probabilities: Sequence[float],
) -> float:
    """Compute Pearson chi-square statistic for discrete support draws."""
    if not samples:
        raise ValueError("samples must not be empty")
    n = len(samples)
    counts = {round(float(val), 12): 0 for val in support}
    for s in samples:
        key = round(float(s), 12)
        if key not in counts:
            raise ValueError(f"draw {s} outside discrete support {support}")
        counts[key] += 1
    chi2 = 0.0
    for val, prob in zip(support, probabilities, strict=True):
        expected = n * float(prob)
        observed = counts[round(float(val), 12)]
        chi2 += ((observed - expected) ** 2) / expected
    return chi2


# ---------------------------------------------------------------------------
# Synthetic SEQUENTIAL + Concurrent Dataset Builders (§7 T9.0, T9.2, T9.5)
# ---------------------------------------------------------------------------


def canonical_schedule_rows_sha256(rows: Sequence[Mapping[str, Any]]) -> str:
    """Compute canonical SHA-256 of schedule rows sorted by attempt_index."""
    ordered = sorted(rows, key=lambda r: int(r["attempt_index"]))
    hasher = hashlib.sha256()
    for row in ordered:
        line = json.dumps(
            dict(row),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        )
        hasher.update((line + "\n").encode("utf-8"))
    return hasher.hexdigest()


@dataclass(frozen=True, slots=True)
class SyntheticT9Dataset:
    train_rows: tuple[dict[str, Any], ...]
    selection_rows: tuple[dict[str, Any], ...]
    schedule_rows_by_run: dict[str, tuple[dict[str, Any], ...]]
    schedule_sha256_by_run: dict[str, str]
    final_bundles: tuple[dict[str, Any], ...]


def build_synthetic_t9_dataset(
    *,
    seq_rows_per_mode: int = 200,
    concurrent_rows_per_mode: int = 80,
    selection_rows_per_run: int = 24,
    seed: int = 20261026,
) -> SyntheticT9Dataset:
    """Build deterministic synthetic TRAIN, SELECTION, and multi-regime FINAL data.

    In this synthetic ground truth:
    - Isolated SEQUENTIAL execution (c_adm=1, q_adm=0) has base service time ~0.18-0.26s.
    - Concurrent execution (c_adm > 1, q_adm > 0) inflates service time by c_adm**0.65 * (1 + 0.08 * q_adm),
      so a concurrent service model evaluated at realized concurrent states is ~2.5x slower than S0!
    """
    rng = random.Random(seed)
    train_rows: list[dict[str, Any]] = []
    selection_rows: list[dict[str, Any]] = []

    fixed_supports = ((64, 16), (128, 32))
    natural_supports = (
        ("SYNTHETIC_RETRIEVAL", 64, 16),
        ("BOUNDED_SUMMARIZATION", 128, 32),
    )

    # 1. Eligible SEQUENTIAL TRAIN rows (c_adm=1, q_adm=0) for S0 and main service model
    for idx in range(seq_rows_per_mode):
        lin, m_cap = fixed_supports[idx % len(fixed_supports)]
        base_s = 0.12 + 0.0004 * lin + 0.003 * m_cap
        noise = math.exp(rng.gauss(0.0, 0.06))
        train_rows.append(
            {
                "request_id": f"train-seq-fixed-{idx}",
                "run_id": f"e1-seq-fixed-{idx % 2}",
                "model_id": "main7b",
                "stage": "E1",
                "arrival_mode": "SEQUENTIAL",
                "split": "TRAIN",
                "generation_mode": "FIXED_LENGTH",
                "task_class": "SYNTHETIC_RETRIEVAL",
                "completed": True,
                "state_qualified": True,
                "input_tokens": lin,
                "output_max_tokens": m_cap,
                "output_tokens": m_cap,
                "c_adm": 1,
                "q_adm": 0,
                "service_s": round(base_s * noise, 6),
            }
        )

    for idx in range(seq_rows_per_mode):
        tc, lin, m_cap = natural_supports[idx % len(natural_supports)]
        n_tok = max(4, min(m_cap, round(0.55 * m_cap + (idx % 5 - 2) * 2)))
        base_s = 0.11 + 0.0004 * lin + 0.0032 * n_tok
        noise = math.exp(rng.gauss(0.0, 0.06))
        train_rows.append(
            {
                "request_id": f"train-seq-nat-{idx}",
                "run_id": f"e1-seq-nat-{idx % 2}",
                "model_id": "main7b",
                "stage": "E1",
                "arrival_mode": "SEQUENTIAL",
                "split": "TRAIN",
                "generation_mode": "NATURAL_EOS",
                "task_class": tc,
                "completed": True,
                "state_qualified": True,
                "input_tokens": lin,
                "output_max_tokens": m_cap,
                "output_tokens": n_tok,
                "c_adm": 1,
                "q_adm": 0,
                "service_s": round(base_s * noise, 6),
            }
        )

    # 2. Concurrent TRAIN rows (c_adm > 1) that inflate service time under concurrency
    for idx in range(concurrent_rows_per_mode):
        lin, m_cap = fixed_supports[idx % len(fixed_supports)]
        c_adm = 2 + (idx % 7)
        q_adm = idx % 4
        base_s = 0.12 + 0.0004 * lin + 0.003 * m_cap
        inflated_s = base_s * (c_adm**0.65) * (1.0 + 0.06 * q_adm) * math.exp(rng.gauss(0.0, 0.06))
        train_rows.append(
            {
                "request_id": f"train-conc-fixed-{idx}",
                "run_id": f"e3-train-fixed-{idx % 2}",
                "model_id": "main7b",
                "stage": "E3",
                "arrival_mode": "POISSON_RHO",
                "split": "TRAIN",
                "generation_mode": "FIXED_LENGTH",
                "task_class": "SYNTHETIC_RETRIEVAL",
                "completed": True,
                "state_qualified": True,
                "input_tokens": lin,
                "output_max_tokens": m_cap,
                "output_tokens": m_cap,
                "c_adm": c_adm,
                "q_adm": q_adm,
                "service_s": round(inflated_s, 6),
            }
        )

        tc, lin_n, m_cap_n = natural_supports[idx % len(natural_supports)]
        n_tok = max(4, min(m_cap_n, round(0.55 * m_cap_n + (idx % 5 - 2) * 2)))
        base_s_n = 0.11 + 0.0004 * lin_n + 0.0032 * n_tok
        inflated_s_n = (
            base_s_n * (c_adm**0.65) * (1.0 + 0.06 * q_adm) * math.exp(rng.gauss(0.0, 0.06))
        )
        train_rows.append(
            {
                "request_id": f"train-conc-nat-{idx}",
                "run_id": f"e3-train-nat-{idx % 2}",
                "model_id": "main7b",
                "stage": "E3",
                "arrival_mode": "POISSON_RHO",
                "split": "TRAIN",
                "generation_mode": "NATURAL_EOS",
                "task_class": tc,
                "completed": True,
                "state_qualified": True,
                "input_tokens": lin_n,
                "output_max_tokens": m_cap_n,
                "output_tokens": n_tok,
                "c_adm": c_adm,
                "q_adm": q_adm,
                "service_s": round(inflated_s_n, 6),
            }
        )

    # 3. SELECTION rows across 2 runs
    for run_idx in range(2):
        run_id = f"sel-run-{run_idx + 1}"
        for idx in range(selection_rows_per_run):
            is_fixed = (idx % 2) == 0
            c_adm = 1 + (idx % 4)
            q_adm = idx % 2
            if is_fixed:
                lin, m_cap = fixed_supports[idx % len(fixed_supports)]
                tc = "SYNTHETIC_RETRIEVAL"
                gmode = "FIXED_LENGTH"
                n_tok = m_cap
                base_s = 0.12 + 0.0004 * lin + 0.003 * m_cap
            else:
                tc, lin, m_cap = natural_supports[idx % len(natural_supports)]
                gmode = "NATURAL_EOS"
                n_tok = max(4, min(m_cap, round(0.55 * m_cap)))
                base_s = 0.11 + 0.0004 * lin + 0.0032 * n_tok
            svc_s = base_s * (c_adm**0.65) * (1.0 + 0.06 * q_adm) * math.exp(rng.gauss(0.0, 0.05))
            selection_rows.append(
                {
                    "request_id": f"{run_id}-req-{idx}",
                    "run_id": run_id,
                    "model_id": "main7b",
                    "stage": "E3",
                    "arrival_mode": "POISSON_RHO",
                    "split": "SELECTION",
                    "generation_mode": gmode,
                    "task_class": tc,
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": lin,
                    "output_max_tokens": m_cap,
                    "output_tokens": n_tok,
                    "c_adm": c_adm,
                    "q_adm": q_adm,
                    "service_s": round(svc_s, 6),
                }
            )

    # 4. Multi-regime FINAL bundles and frozen concrete schedules
    # Regimes:
    # - e3-rho040-r1, e3-rho040-r2 (POISSON_RHO, rho_nominal=0.40, lambda=1.5)
    # - e3-rho085-r1 (POISSON_RHO, rho_nominal=0.85, lambda=3.2)
    # - e4-periodic-r1 (PERIODIC_POISSON, rho_nominal=0.60, lambda=2.2)
    # - e1-seq-r1 (SEQUENTIAL, rho_nominal=None, lambda=None)
    regime_specs = (
        ("e3-rho040-r1", "E3", "POISSON_RHO", 0.40, 1.5),
        ("e3-rho040-r2", "E3", "POISSON_RHO", 0.40, 1.5),
        ("e3-rho085-r1", "E3", "POISSON_RHO", 0.85, 3.2),
        ("e4-periodic-r1", "E4", "PERIODIC_POISSON", 0.60, 2.2),
        ("e1-seq-r1", "E1", "SEQUENTIAL", None, None),
    )

    schedule_rows_by_run: dict[str, tuple[dict[str, Any], ...]] = {}
    schedule_sha256_by_run: dict[str, str] = {}
    final_bundles: list[dict[str, Any]] = []

    for run_id, stage, arrival_mode, rho_nom, lam_rps in regime_specs:
        sched_rows: list[dict[str, Any]] = []
        rec_rows: list[dict[str, Any]] = []
        cur_t = 0.0
        n_attempts = 16
        for idx in range(n_attempts):
            step = 0.45 if lam_rps is None else (1.0 / lam_rps) * (0.7 + 0.6 * ((idx % 3) / 2.0))
            if idx > 0:
                cur_t = round(cur_t + step, 6)
            is_fixed = (idx % 2) == 0
            if is_fixed:
                lin, m_cap = fixed_supports[idx % len(fixed_supports)]
                tc = "SYNTHETIC_RETRIEVAL"
                gmode = "FIXED_LENGTH"
                n_tok = m_cap
            else:
                tc, lin, m_cap = natural_supports[idx % len(natural_supports)]
                gmode = "NATURAL_EOS"
                n_tok = max(8, min(m_cap, round(0.55 * m_cap)))

            req_id = f"{run_id}-req-{idx:03d}"
            sched_row = {
                "phase": "MEASUREMENT",
                "run_id": run_id,
                "model_id": "main7b",
                "stage": stage,
                "arrival_mode": arrival_mode,
                "attempt_index": idx,
                "request_id": req_id,
                "planned_offset_s": cur_t,
                "input_tokens": lin,
                "output_max_tokens": m_cap,
                "task_class": tc,
                "generation_mode": gmode,
            }
            sched_rows.append(sched_row)

            c_adm = 1 if arrival_mode == "SEQUENTIAL" else (1 + (idx % 3))
            q_adm = 0 if arrival_mode == "SEQUENTIAL" else (idx % 2)
            svc_s = round(0.22 * (c_adm**0.5), 6)
            wait_s = 0.0 if arrival_mode == "SEQUENTIAL" else round(0.04 * idx * (rho_nom or 0.5), 6)
            rec_rows.append(
                {
                    "request_id": req_id,
                    "attempt_index": idx,
                    "run_id": run_id,
                    "model_id": "main7b",
                    "stage": stage,
                    "arrival_mode": arrival_mode,
                    "rho_nominal": rho_nom,
                    "split": "FINAL",
                    "generation_mode": gmode,
                    "task_class": tc,
                    "completed": True,
                    "state_qualified": True,
                    "input_tokens": lin,
                    "output_max_tokens": m_cap,
                    "output_tokens": n_tok,
                    "planned_offset_s": cur_t,
                    "arrival_s": round(cur_t + 0.001 * idx, 6),
                    "service_s": svc_s,
                    "wait_s": wait_s,
                    "total_s": round(wait_s + svc_s, 6),
                    "c_adm": c_adm,
                    "q_adm": q_adm,
                }
            )

        sched_tuple = tuple(sched_rows)
        sched_sha = canonical_schedule_rows_sha256(sched_tuple)
        schedule_rows_by_run[run_id] = sched_tuple
        schedule_sha256_by_run[run_id] = sched_sha
        final_bundles.append(
            {
                "run_id": run_id,
                "model_id": "main7b",
                "stage": stage,
                "arrival_mode": arrival_mode,
                "rho_nominal": rho_nom,
                "actual_lambda_rps": lam_rps,
                "schedule_sha256": sched_sha,
                "planned_schedule": list(sched_tuple),
                "records": rec_rows,
                # Gap 8B (8B-1): verified drained empty start of the synthetic run.
                "drain_evidence": {
                    "drained": True,
                    "active_after_drain": 0,
                    "waiting_after_drain": 0,
                },
            }
        )

    return SyntheticT9Dataset(
        train_rows=tuple(train_rows),
        selection_rows=tuple(selection_rows),
        schedule_rows_by_run=schedule_rows_by_run,
        schedule_sha256_by_run=schedule_sha256_by_run,
        final_bundles=tuple(final_bundles),
    )
