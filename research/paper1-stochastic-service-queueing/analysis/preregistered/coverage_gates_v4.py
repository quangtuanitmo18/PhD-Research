"""Coverage gates of campaign v4 on TRAIN rows (signed DR-4 section 5; DR-2 R2.6; DR-3 R3.3, R3.8,
R3.12). Checked before the freeze; a failed gate lists the pre-declared action, it never changes
data. FINAL rows are refused; SELECTION rows are refused for the TRAIN gates.

Row keys: ``split``, ``mark`` (the MIX1 mark, e.g. ``"1024x1024"``), ``prompt_id``, ``c_adm``,
``generation_mode``, ``output_tokens``, ``output_max_tokens``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any, Final

from analysis.main.length_model import require_split
from analysis.main.service_rate import CL_LEVELS, ServiceRateEstimate

SCHEMA: Final = "p1-coverage-gates-v4"
# Signed uniform-cap amendment A1 (2026-11-25): one output cap for all four MIX1 marks.
MIX1_MARKS: Final = ("64x1024", "256x1024", "1024x1024", "4096x1024")
MIN_DISTINCT_PROMPTS_PER_MARK: Final = 200
MIN_ROWS_PER_C_ADM: Final = 100
K_SLOTS: Final = 16
MIN_CAP_HITS: Final = 50
MIN_NATURAL_STOPS: Final = 50
MIN_PROMPTS_PER_SLICE_CELL: Final = 64
MAX_TOP_UPS_PER_GATE_AND_CELL: Final = 1


def _natural(rows: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [r for r in rows if str(r.get("generation_mode", "NATURAL_EOS")) == "NATURAL_EOS"]


def distinct_prompts_gate(train: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """DR-3 R3.12: at least 200 distinct prompts per MIX1 mark in TRAIN."""
    prompts: dict[str, set[str]] = defaultdict(set)
    for row in train:
        prompts[str(row["mark"])].add(str(row["prompt_id"]))
    counts = {mark: len(prompts.get(mark, ())) for mark in MIX1_MARKS}
    failing = [m for m, c in counts.items() if c < MIN_DISTINCT_PROMPTS_PER_MARK]
    return {"gate": "DISTINCT_PROMPTS_PER_MARK", "threshold": MIN_DISTINCT_PROMPTS_PER_MARK,
            "counts": counts, "failing": failing, "passed": not failing,
            "action": "limitation stated; no top-up possible" if failing else None}


def c_adm_gate(train: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """WP5: at least 100 completed NATURAL_EOS TRAIN rows at every C_adm = 1..16 (contiguous)."""
    counts = dict.fromkeys(range(1, K_SLOTS + 1), 0)
    for row in _natural(train):
        level = int(row["c_adm"])
        if level in counts:
            counts[level] += 1
    failing = [c for c, n in counts.items() if n < MIN_ROWS_PER_C_ADM]
    return {"gate": "C_ADM_LEVELS", "threshold": MIN_ROWS_PER_C_ADM, "counts": counts,
            "failing": failing, "passed": not failing,
            "action": ("one more TRAIN seed for the OPEN-DEV cell nearest (in mean running count) "
                       "to each missing level; at most one per gate and cell") if failing else None}


def mu_precision_gate(estimate: ServiceRateEstimate) -> dict[str, object]:
    """DR-2 R2.6 (two tiers) as computed by ``estimate_mu``; top-up goes to the nearest CL-MIX1 k."""
    failing = [c + 1 for c, ok in enumerate(estimate.passes_precision) if not ok]
    top_up = {c: max(CL_LEVELS, key=lambda k: (-abs(k - c), k)) for c in failing}
    return {"gate": "MU_HAT_PRECISION", "failing": failing, "passed": not failing,
            "top_up_cl_mix1_k": top_up,
            "action": "one more TRAIN seed for the listed CL-MIX1 k (ties to the larger k)" if failing else None}


def hazard_support_gate(train: Sequence[Mapping[str, Any]]) -> dict[str, object]:
    """DR-3 R3.8: per mark, at least 50 cap hits (N = M) and 50 natural stops (N < M)."""
    caps = dict.fromkeys(MIX1_MARKS, 0)
    stops = dict.fromkeys(MIX1_MARKS, 0)
    for row in _natural(train):
        mark = str(row["mark"])
        if mark not in caps:
            continue
        if int(row["output_tokens"]) >= int(row["output_max_tokens"]):
            caps[mark] += 1
        else:
            stops[mark] += 1
    failing = [m for m in MIX1_MARKS if caps[m] < MIN_CAP_HITS or stops[m] < MIN_NATURAL_STOPS]
    return {"gate": "HAZARD_SUPPORT", "cap_hits": caps, "natural_stops": stops, "failing": failing,
            "passed": not failing,
            "action": "limitation of the N model stated for the mark; no data added" if failing else None}


def slice_cell_gate(prompts_by_cell: Mapping[tuple[str, str], int]) -> dict[str, object]:
    """DR-3 R3.3 floor: at least 64 prompts per (L bin, split) slice cell (design metadata)."""
    failing = sorted(f"{b}|{s}" for (b, s), n in prompts_by_cell.items() if n < MIN_PROMPTS_PER_SLICE_CELL)
    return {"gate": "SLICE_CELL_FLOOR", "threshold": MIN_PROMPTS_PER_SLICE_CELL,
            "counts": {f"{b}|{s}": n for (b, s), n in sorted(prompts_by_cell.items())},
            "failing": failing, "passed": not failing,
            "action": "limitation stated" if failing else None}


def coverage_report(
    train: Sequence[Mapping[str, Any]], *, mu_estimate: ServiceRateEstimate | None = None,
    prompts_by_cell: Mapping[tuple[str, str], int] | None = None,
) -> dict[str, object]:
    if not train:
        raise ValueError("train records must not be empty")
    require_split(train, "TRAIN", caller="coverage_report")
    gates = [distinct_prompts_gate(train), c_adm_gate(train), hazard_support_gate(train)]
    if mu_estimate is not None:
        gates.append(mu_precision_gate(mu_estimate))
    if prompts_by_cell is not None:
        gates.append(slice_cell_gate(prompts_by_cell))
    return {"schema": SCHEMA, "split": "TRAIN", "max_top_ups_per_gate_and_cell": MAX_TOP_UPS_PER_GATE_AND_CELL,
            "gates": gates, "all_passed": all(g["passed"] for g in gates)}
