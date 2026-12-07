"""Pure stdlib hierarchical uncertainty, paired block resampling, and adequacy gates (Task T10).

This module has zero imports from ``analysis.main.*`` and uses only the Python 3.12
standard library so that resampling, interval summaries, decision rules, and policy
validation remain side-effect-free and independently testable.
"""

from __future__ import annotations

import hashlib
import math
import random
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

UNCERTAINTY_POLICY_SCHEMA_VERSION = "paper1-uncertainty-policy-v1"
DEFAULT_BOOTSTRAP_REPETITIONS = 2000
DEFAULT_BASE_SEED = 20261013
DEFAULT_PRIMARY_BLOCK_SIZE = 100
DEFAULT_SENSITIVITY_BLOCK_SIZES: tuple[int, ...] = (50, 200)
DEFAULT_INTERVAL_LEVEL = 0.95
DEFAULT_QUANTILE_METHOD = "hyndman_fan_7"
DEFAULT_MIN_CLUSTERS_FOR_DECISION = 3
DEFAULT_MIN_USABLE_FRACTION = 0.95
DEFAULT_ORDINARY_MIN_COMPLETIONS = 2000
DEFAULT_MC_ERROR_FRACTION = 0.10
DEFAULT_BLOCK_SENSITIVITY_RULE = "DOWNGRADE_PASS_IF_ANY_SENSITIVITY_DIFFERS"
DEFAULT_DEADLINE_CENSORING_RULE = "evaluate_lower_and_upper_bounds"
# DR-5 section 3 (signed 2026-11-14): the primary FINAL interval is the per-seed t interval
# of the mean per-run error; the hierarchical bootstrap is a sensitivity analysis.
PRIMARY_INTERVAL_PER_SEED_T = "PER_SEED_T"
DEFAULT_PRIMARY_INTERVAL = PRIMARY_INTERVAL_PER_SEED_T
FINAL_RUNS_PER_CELL = 6

FROZEN_THRESHOLDS: dict[str, float] = {
    "mean": 0.10,
    "p95": 0.15,
    "p99": 0.20,
    "deadline": 0.05,
}

DEFAULT_NEAR_ZERO: dict[str, float] = {
    "reference_cutoff_s": 0.001,
    "mean_s": 0.001,
    "p95_s": 0.001,
    "p99_s": 0.002,
}

DEFAULT_TAIL_POLICY: dict[str, Any] = {
    "tail_cells": ("E3:0.75", "E3:0.92", "E4"),
    "min_completions_per_run": 10000,
    "max_p99_relative_half_width": 0.20,
}

# Signed sample-size record 2026-12-04 §4 B1 (option (a)) and its §9 pins; reviewer ruling 2026-12-07
# (record 1 §12 item 6): the per-run completion floors of campaign v4. Keyed to the v4 contract only:
# the frozen policy above (DEFAULT_TAIL_POLICY, DEFAULT_ORDINARY_MIN_COMPLETIONS) and its payload stay
# unchanged, so earlier campaigns and their reports are unchanged.
# Record 1 §6.2 (reviewer ruling 2026-12-07): B1 sets two floors, an ordinary floor (mean, p95,
# on-time probability) and a p99 floor; the 5 000 at E3:0.75 and the 10 000 at E3:0.92 are p99 floors.
V4_CAMPAIGN_CONTRACT = "nvidia-campaign-v4"
V4_TAIL_CELLS: tuple[str, ...] = ("E3:0.92", "E4")  # E3:0.75 leaves the tail cells (B1)
V4_ORDINARY_MIN_COMPLETIONS = 2000  # "stays 2 000 elsewhere"
V4_ORDINARY_FLOORS: dict[str, int] = {
    "E3:0.20": 1000, "E3:0.40": 1000, "E3:0.60": 1000,
    "E3:0.75": 2000, "E3:0.85": 2000, "E3:0.92": 2000, "E4": 2000,
}
V4_P99_FLOORS: dict[str, int] = {
    "E3:0.20": 1000, "E3:0.40": 1000, "E3:0.60": 1000,
    "E3:0.75": 5000, "E3:0.85": 2000, "E3:0.92": 10000, "E4": 10000,
}


def _v4_floor(table: Mapping[str, int], cell_key: str) -> int:
    key = str(cell_key)
    if key in table:
        return table[key]
    # an E3 / E4 key outside the signed set is a caller error, never a silent 2 000 (review M-1)
    if key == "E3" or key == "E4" or key.startswith(("E3:", "E4:")):
        raise ValueError(f"unknown v4 E3/E4 cell key {key!r}; known: {sorted(table)}")
    return V4_ORDINARY_MIN_COMPLETIONS


def v4_is_tail_cell(cell_key: str) -> bool:
    """A v4 tail cell (B1): E3:0.92 and E4."""
    return str(cell_key) in V4_TAIL_CELLS


def v4_ordinary_completion_floor(cell_key: str) -> int:
    """Ordinary per-run floor of a v4 cell (mean, p95, on-time probability; record 1 §6.2):
    1 000 at E3 0.20/0.40/0.60, 2 000 elsewhere (E3 0.75/0.85/0.92, E4, E5, E6, OPEN-DEV)."""
    return _v4_floor(V4_ORDINARY_FLOORS, cell_key)


def v4_p99_completion_floor(cell_key: str) -> int:
    """p99 per-run floor of a v4 cell (record 1 §6.2): 1 000 at E3 0.20/0.40/0.60, 5 000 at E3 0.75,
    2 000 at E3 0.85, 10 000 at E3 0.92 and E4, 2 000 elsewhere. Campaign v4 has no E4 cell; the E4
    values (ordinary 2 000, p99 10 000) follow sample-size §4 (E4 is a tail cell), accepted by the
    reviewer on 2026-12-07."""
    return _v4_floor(V4_P99_FLOORS, cell_key)


DEFAULT_CENSORING_POLICY: dict[str, Any] = {
    "quantile_unresolved": "+inf",
    "mean_max_censored_share": 0.01,
}

DEFAULT_COVERAGE_POLICY: dict[str, Any] = {
    "levels": (0.80, 0.90),
    "tolerance": 0.05,
}

DEFAULT_RESIDUAL_RULE: dict[str, Any] = {
    "min_replicates": 2,
    "bias_threshold": 0.10,
    "min_stratum_n": 100,
    "axes": ("rho", "c_adm"),
}

DEFAULT_MODEL_B_POLICY: dict[str, Any] = {
    "metric": "PAIRED_RELATIVE_CRPS_REDUCTION",
    "min_point_reduction": 0.10,
    "min_lower_bound": 0.0,
    "min_selection_clusters": 3,
}

BLOCKING_INTERVAL_FLAGS: frozenset[str] = frozenset(
    {
        "INSUFFICIENT_CLUSTERS",
        "LOW_USABLE_RESAMPLES",
        "DEGENERATE_UNCERTAINTY",
        "MC_ERROR_NOT_NEGLIGIBLE",
        "INSUFFICIENT_COMPLETIONS",
        "INSUFFICIENT_TAIL_PRECISION",
        "CENSORED_TAIL",
        "CENSORED_MEAN",
        "BLOCK_SIZE_SENSITIVE",
        "DEADLINE_CENSORING_BOUNDS_DISAGREE",
        "NONPOSITIVE_BASELINE_CRPS",
    }
)

NON_DEGENERATE_BLOCKING_FLAGS: frozenset[str] = BLOCKING_INTERVAL_FLAGS - frozenset(
    {"DEGENERATE_UNCERTAINTY"}
)


def _require_strict_int(val: Any, name: str, *, min_value: int | None = None) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"{name} must be a strict int (not bool), got {val!r}")  # noqa: TRY004
    if min_value is not None and val < min_value:
        raise ValueError(f"{name} must be >= {min_value}, got {val}")
    return val


def _require_strict_float(
    val: Any,
    name: str,
    *,
    min_value: float | None = None,
    max_value: float | None = None,
    strict_bounds: bool = False,
) -> float:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"{name} must be a finite number (not bool), got {val!r}")  # noqa: TRY004
    fval = float(val)
    if not math.isfinite(fval):
        raise ValueError(f"{name} must be finite, got {val!r}")
    if min_value is not None:
        if strict_bounds and fval <= min_value:
            raise ValueError(f"{name} must be > {min_value}, got {fval}")
        if not strict_bounds and fval < min_value:
            raise ValueError(f"{name} must be >= {min_value}, got {fval}")
    if max_value is not None:
        if strict_bounds and fval >= max_value:
            raise ValueError(f"{name} must be < {max_value}, got {fval}")
        if not strict_bounds and fval > max_value:
            raise ValueError(f"{name} must be <= {max_value}, got {fval}")
    return fval


def _require_exact_keys(mapping: Any, expected_keys: set[str], context: str) -> Mapping[str, Any]:
    if not isinstance(mapping, Mapping):
        raise ValueError(f"{context} must be a mapping, got {type(mapping).__name__}")  # noqa: TRY004
    actual_keys = set(mapping.keys())
    if actual_keys != expected_keys:
        missing = sorted(expected_keys - actual_keys)
        extra = sorted(actual_keys - expected_keys)
        raise ValueError(f"{context} keys mismatch: missing={missing}, extra={extra}")
    return mapping


@dataclass(frozen=True, slots=True)
class UncertaintyPolicy:
    """Frozen evaluation uncertainty and adequacy policy bound into model-manifest.json."""

    schema_version: str = UNCERTAINTY_POLICY_SCHEMA_VERSION
    bootstrap_repetitions: int = DEFAULT_BOOTSTRAP_REPETITIONS
    base_seed: int = DEFAULT_BASE_SEED
    primary_block_size: int = DEFAULT_PRIMARY_BLOCK_SIZE
    sensitivity_block_sizes: tuple[int, ...] = DEFAULT_SENSITIVITY_BLOCK_SIZES
    interval_level: float = DEFAULT_INTERVAL_LEVEL
    quantile_method: str = DEFAULT_QUANTILE_METHOD
    min_clusters_for_decision: int = DEFAULT_MIN_CLUSTERS_FOR_DECISION
    min_usable_fraction: float = DEFAULT_MIN_USABLE_FRACTION
    thresholds: Mapping[str, float] = field(default_factory=lambda: dict(FROZEN_THRESHOLDS))
    near_zero: Mapping[str, float] = field(default_factory=lambda: dict(DEFAULT_NEAR_ZERO))
    tail: Mapping[str, Any] = field(default_factory=lambda: dict(DEFAULT_TAIL_POLICY))
    ordinary_min_completions: int = DEFAULT_ORDINARY_MIN_COMPLETIONS
    censoring: Mapping[str, Any] = field(default_factory=lambda: dict(DEFAULT_CENSORING_POLICY))
    deadline_censoring: str = DEFAULT_DEADLINE_CENSORING_RULE
    coverage: Mapping[str, Any] = field(default_factory=lambda: dict(DEFAULT_COVERAGE_POLICY))
    mc_error_fraction: float = DEFAULT_MC_ERROR_FRACTION
    block_sensitivity_rule: str = DEFAULT_BLOCK_SENSITIVITY_RULE
    residual_rule: Mapping[str, Any] = field(default_factory=lambda: dict(DEFAULT_RESIDUAL_RULE))
    model_b: Mapping[str, Any] = field(default_factory=lambda: dict(DEFAULT_MODEL_B_POLICY))
    primary_interval: str = DEFAULT_PRIMARY_INTERVAL

    def __post_init__(self) -> None:
        if self.primary_interval != PRIMARY_INTERVAL_PER_SEED_T:
            raise ValueError(
                f"primary_interval must equal {PRIMARY_INTERVAL_PER_SEED_T!r}, got {self.primary_interval!r}"
            )
        if self.schema_version != UNCERTAINTY_POLICY_SCHEMA_VERSION:
            raise ValueError(
                f"Invalid schema_version {self.schema_version!r}; expected {UNCERTAINTY_POLICY_SCHEMA_VERSION!r}"
            )
        _require_strict_int(
            self.bootstrap_repetitions,
            "bootstrap_repetitions",
            min_value=DEFAULT_BOOTSTRAP_REPETITIONS,
        )
        _require_strict_int(self.base_seed, "base_seed", min_value=1)
        if self.base_seed != DEFAULT_BASE_SEED:
            raise ValueError(f"base_seed must equal {DEFAULT_BASE_SEED}, got {self.base_seed}")
        _require_strict_int(self.primary_block_size, "primary_block_size", min_value=1)
        if self.primary_block_size != DEFAULT_PRIMARY_BLOCK_SIZE:
            raise ValueError(
                f"primary_block_size must equal {DEFAULT_PRIMARY_BLOCK_SIZE}, got {self.primary_block_size}"
            )

        if (
            not isinstance(self.sensitivity_block_sizes, (tuple, list))
            or not self.sensitivity_block_sizes
        ):
            raise ValueError(
                "sensitivity_block_sizes must be a non-empty sequence of positive ints"
            )
        sens_tuple = tuple(
            _require_strict_int(x, "sensitivity_block_sizes[]", min_value=1)
            for x in self.sensitivity_block_sizes
        )
        if list(sens_tuple) != sorted(set(sens_tuple)):
            raise ValueError(
                f"sensitivity_block_sizes must be strictly sorted and unique, got {sens_tuple}"
            )
        if self.primary_block_size in sens_tuple:
            raise ValueError(
                f"sensitivity_block_sizes {sens_tuple} must not contain primary_block_size={self.primary_block_size}"
            )
        if sens_tuple != DEFAULT_SENSITIVITY_BLOCK_SIZES:
            raise ValueError(
                f"sensitivity_block_sizes must equal {DEFAULT_SENSITIVITY_BLOCK_SIZES}, got {sens_tuple}"
            )
        object.__setattr__(self, "sensitivity_block_sizes", sens_tuple)

        _require_strict_float(
            self.interval_level,
            "interval_level",
            min_value=0.0,
            max_value=1.0,
            strict_bounds=True,
        )
        if abs(self.interval_level - DEFAULT_INTERVAL_LEVEL) > 1e-12:
            raise ValueError(
                f"interval_level must equal {DEFAULT_INTERVAL_LEVEL}, got {self.interval_level}"
            )
        if self.quantile_method != DEFAULT_QUANTILE_METHOD:
            raise ValueError(f"Unsupported quantile_method {self.quantile_method!r}")
        _require_strict_int(
            self.min_clusters_for_decision, "min_clusters_for_decision", min_value=3
        )
        if self.min_clusters_for_decision != DEFAULT_MIN_CLUSTERS_FOR_DECISION:
            raise ValueError(
                f"min_clusters_for_decision must equal {DEFAULT_MIN_CLUSTERS_FOR_DECISION}, got {self.min_clusters_for_decision}"
            )
        _require_strict_float(
            self.min_usable_fraction,
            "min_usable_fraction",
            min_value=0.0,
            max_value=1.0,
            strict_bounds=False,
        )
        if abs(self.min_usable_fraction - DEFAULT_MIN_USABLE_FRACTION) > 1e-12:
            raise ValueError(
                f"min_usable_fraction must equal {DEFAULT_MIN_USABLE_FRACTION}, got {self.min_usable_fraction}"
            )

        # Validate thresholds against §16 frozen constants
        _require_exact_keys(self.thresholds, set(FROZEN_THRESHOLDS.keys()), "thresholds")
        norm_thresholds: dict[str, float] = {}
        for k, expected_v in FROZEN_THRESHOLDS.items():
            v = _require_strict_float(
                self.thresholds[k], f"thresholds.{k}", min_value=0.0, strict_bounds=True
            )
            if abs(v - expected_v) > 1e-12:
                raise ValueError(
                    f"thresholds.{k}={v} differs from frozen research design §16 value {expected_v}"
                )
            norm_thresholds[k] = v
        object.__setattr__(self, "thresholds", norm_thresholds)

        # Validate near_zero against §16 frozen constants
        _require_exact_keys(self.near_zero, set(DEFAULT_NEAR_ZERO.keys()), "near_zero")
        norm_nz: dict[str, float] = {}
        for k, expected_nz in DEFAULT_NEAR_ZERO.items():
            v = _require_strict_float(
                self.near_zero[k], f"near_zero.{k}", min_value=0.0, strict_bounds=True
            )
            if abs(v - expected_nz) > 1e-12:
                raise ValueError(
                    f"near_zero.{k}={v} differs from frozen research design §16 value {expected_nz}"
                )
            norm_nz[k] = v
        object.__setattr__(self, "near_zero", norm_nz)

        # Validate tail against §4.7 / §16 frozen constants
        _require_exact_keys(self.tail, set(DEFAULT_TAIL_POLICY.keys()), "tail")
        raw_tc = self.tail["tail_cells"]
        if not isinstance(raw_tc, (tuple, list)) or not raw_tc:
            raise ValueError("tail.tail_cells must be a non-empty sequence of strings")
        tc_tuple = tuple(str(x).strip() for x in raw_tc)
        if any(not x or not isinstance(orig, str) for x, orig in zip(tc_tuple, raw_tc)):
            raise ValueError("tail.tail_cells entries must be non-empty strings")
        if len(set(tc_tuple)) != len(tc_tuple):
            raise ValueError("tail.tail_cells must not contain duplicates")
        if tc_tuple != tuple(DEFAULT_TAIL_POLICY["tail_cells"]):
            raise ValueError(
                f"tail.tail_cells must equal {DEFAULT_TAIL_POLICY['tail_cells']}, got {tc_tuple}"
            )
        min_comp = _require_strict_int(
            self.tail["min_completions_per_run"], "tail.min_completions_per_run", min_value=10000
        )
        if min_comp != int(DEFAULT_TAIL_POLICY["min_completions_per_run"]):
            raise ValueError(
                f"tail.min_completions_per_run must equal {DEFAULT_TAIL_POLICY['min_completions_per_run']}, got {min_comp}"
            )
        max_hw = _require_strict_float(
            self.tail["max_p99_relative_half_width"],
            "tail.max_p99_relative_half_width",
            min_value=0.0,
            max_value=0.20,
            strict_bounds=False,
        )
        if abs(max_hw - float(DEFAULT_TAIL_POLICY["max_p99_relative_half_width"])) > 1e-12:
            raise ValueError(
                f"tail.max_p99_relative_half_width must equal {DEFAULT_TAIL_POLICY['max_p99_relative_half_width']}, got {max_hw}"
            )
        object.__setattr__(
            self,
            "tail",
            {
                "tail_cells": tc_tuple,
                "min_completions_per_run": min_comp,
                "max_p99_relative_half_width": max_hw,
            },
        )

        _require_strict_int(self.ordinary_min_completions, "ordinary_min_completions", min_value=1)
        if self.ordinary_min_completions != DEFAULT_ORDINARY_MIN_COMPLETIONS:
            raise ValueError(
                f"ordinary_min_completions must equal {DEFAULT_ORDINARY_MIN_COMPLETIONS}, got {self.ordinary_min_completions}"
            )

        # Validate censoring against §4.8 frozen constants
        _require_exact_keys(self.censoring, set(DEFAULT_CENSORING_POLICY.keys()), "censoring")
        if self.censoring["quantile_unresolved"] != "+inf":
            raise ValueError("censoring.quantile_unresolved must be '+inf'")
        max_cens_mean = _require_strict_float(
            self.censoring["mean_max_censored_share"],
            "censoring.mean_max_censored_share",
            min_value=0.0,
            max_value=0.01,
            strict_bounds=False,
        )
        if abs(max_cens_mean - float(DEFAULT_CENSORING_POLICY["mean_max_censored_share"])) > 1e-12:
            raise ValueError(
                f"censoring.mean_max_censored_share must equal {DEFAULT_CENSORING_POLICY['mean_max_censored_share']}, got {max_cens_mean}"
            )
        object.__setattr__(
            self,
            "censoring",
            {
                "quantile_unresolved": "+inf",
                "mean_max_censored_share": max_cens_mean,
            },
        )

        if self.deadline_censoring != DEFAULT_DEADLINE_CENSORING_RULE:
            raise ValueError(f"Invalid deadline_censoring {self.deadline_censoring!r}")

        # Validate coverage against §16 frozen constants
        _require_exact_keys(self.coverage, set(DEFAULT_COVERAGE_POLICY.keys()), "coverage")
        raw_levels = self.coverage["levels"]
        if not isinstance(raw_levels, (tuple, list)) or len(raw_levels) != 2:
            raise ValueError("coverage.levels must be [0.80, 0.90]")
        lvl_tuple = tuple(
            _require_strict_float(
                x, "coverage.levels[]", min_value=0.0, max_value=1.0, strict_bounds=True
            )
            for x in raw_levels
        )
        if abs(lvl_tuple[0] - 0.80) > 1e-12 or abs(lvl_tuple[1] - 0.90) > 1e-12:
            raise ValueError(f"coverage.levels must be (0.80, 0.90), got {lvl_tuple}")
        cov_tol = _require_strict_float(
            self.coverage["tolerance"], "coverage.tolerance", min_value=0.0, strict_bounds=True
        )
        if abs(cov_tol - 0.05) > 1e-12:
            raise ValueError(f"coverage.tolerance must be 0.05, got {cov_tol}")
        object.__setattr__(self, "coverage", {"levels": lvl_tuple, "tolerance": cov_tol})

        _require_strict_float(
            self.mc_error_fraction,
            "mc_error_fraction",
            min_value=0.0,
            max_value=1.0,
            strict_bounds=True,
        )
        if abs(self.mc_error_fraction - DEFAULT_MC_ERROR_FRACTION) > 1e-12:
            raise ValueError(
                f"mc_error_fraction must equal {DEFAULT_MC_ERROR_FRACTION}, got {self.mc_error_fraction}"
            )
        if self.block_sensitivity_rule != DEFAULT_BLOCK_SENSITIVITY_RULE:
            raise ValueError(f"Invalid block_sensitivity_rule {self.block_sensitivity_rule!r}")

        # Validate residual_rule against §4.9 frozen constants
        _require_exact_keys(self.residual_rule, set(DEFAULT_RESIDUAL_RULE.keys()), "residual_rule")
        min_rep = _require_strict_int(
            self.residual_rule["min_replicates"], "residual_rule.min_replicates", min_value=2
        )
        if min_rep != int(DEFAULT_RESIDUAL_RULE["min_replicates"]):
            raise ValueError(
                f"residual_rule.min_replicates must equal {DEFAULT_RESIDUAL_RULE['min_replicates']}, got {min_rep}"
            )
        bias_thr = _require_strict_float(
            self.residual_rule["bias_threshold"],
            "residual_rule.bias_threshold",
            min_value=0.0,
            strict_bounds=True,
        )
        if abs(bias_thr - float(DEFAULT_RESIDUAL_RULE["bias_threshold"])) > 1e-12:
            raise ValueError(
                f"residual_rule.bias_threshold must equal {DEFAULT_RESIDUAL_RULE['bias_threshold']}, got {bias_thr}"
            )
        min_n = _require_strict_int(
            self.residual_rule["min_stratum_n"], "residual_rule.min_stratum_n", min_value=1
        )
        if min_n != int(DEFAULT_RESIDUAL_RULE["min_stratum_n"]):
            raise ValueError(
                f"residual_rule.min_stratum_n must equal {DEFAULT_RESIDUAL_RULE['min_stratum_n']}, got {min_n}"
            )
        raw_axes = self.residual_rule["axes"]
        if not isinstance(raw_axes, (tuple, list)) or tuple(raw_axes) != ("rho", "c_adm"):
            raise ValueError(f"residual_rule.axes must be ('rho', 'c_adm'), got {raw_axes!r}")
        object.__setattr__(
            self,
            "residual_rule",
            {
                "min_replicates": min_rep,
                "bias_threshold": bias_thr,
                "min_stratum_n": min_n,
                "axes": ("rho", "c_adm"),
            },
        )

        # Validate model_b against §6 frozen constants
        _require_exact_keys(self.model_b, set(DEFAULT_MODEL_B_POLICY.keys()), "model_b")
        if self.model_b["metric"] != "PAIRED_RELATIVE_CRPS_REDUCTION":
            raise ValueError(f"Invalid model_b.metric {self.model_b['metric']!r}")
        min_pt = _require_strict_float(
            self.model_b["min_point_reduction"],
            "model_b.min_point_reduction",
            min_value=0.0,
            strict_bounds=True,
        )
        if abs(min_pt - 0.10) > 1e-12:
            raise ValueError(f"model_b.min_point_reduction must be 0.10, got {min_pt}")
        min_lb = _require_strict_float(
            self.model_b["min_lower_bound"], "model_b.min_lower_bound", min_value=0.0
        )
        if abs(min_lb - 0.0) > 1e-12:
            raise ValueError(f"model_b.min_lower_bound must be 0.0, got {min_lb}")
        min_sel_k = _require_strict_int(
            self.model_b["min_selection_clusters"], "model_b.min_selection_clusters", min_value=3
        )
        if min_sel_k != int(DEFAULT_MODEL_B_POLICY["min_selection_clusters"]):
            raise ValueError(
                f"model_b.min_selection_clusters must equal {DEFAULT_MODEL_B_POLICY['min_selection_clusters']}, got {min_sel_k}"
            )
        object.__setattr__(
            self,
            "model_b",
            {
                "metric": "PAIRED_RELATIVE_CRPS_REDUCTION",
                "min_point_reduction": min_pt,
                "min_lower_bound": min_lb,
                "min_selection_clusters": min_sel_k,
            },
        )

    @classmethod
    def default(cls) -> UncertaintyPolicy:
        return cls()

    def to_payload(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "bootstrap_repetitions": self.bootstrap_repetitions,
            "base_seed": self.base_seed,
            "primary_block_size": self.primary_block_size,
            "sensitivity_block_sizes": list(self.sensitivity_block_sizes),
            "interval_level": self.interval_level,
            "quantile_method": self.quantile_method,
            "min_clusters_for_decision": self.min_clusters_for_decision,
            "min_usable_fraction": self.min_usable_fraction,
            "thresholds": dict(self.thresholds),
            "near_zero": dict(self.near_zero),
            "tail": {
                "tail_cells": list(self.tail["tail_cells"]),
                "min_completions_per_run": self.tail["min_completions_per_run"],
                "max_p99_relative_half_width": self.tail["max_p99_relative_half_width"],
            },
            "ordinary_min_completions": self.ordinary_min_completions,
            "censoring": dict(self.censoring),
            "deadline_censoring": self.deadline_censoring,
            "coverage": {
                "levels": list(self.coverage["levels"]),
                "tolerance": self.coverage["tolerance"],
            },
            "mc_error_fraction": self.mc_error_fraction,
            "block_sensitivity_rule": self.block_sensitivity_rule,
            "residual_rule": {
                "min_replicates": self.residual_rule["min_replicates"],
                "bias_threshold": self.residual_rule["bias_threshold"],
                "min_stratum_n": self.residual_rule["min_stratum_n"],
                "axes": list(self.residual_rule["axes"]),
            },
            "model_b": dict(self.model_b),
            "primary_interval": self.primary_interval,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, Any]) -> UncertaintyPolicy:
        expected_root_keys = {
            "schema_version",
            "bootstrap_repetitions",
            "base_seed",
            "primary_block_size",
            "sensitivity_block_sizes",
            "interval_level",
            "quantile_method",
            "min_clusters_for_decision",
            "min_usable_fraction",
            "thresholds",
            "near_zero",
            "tail",
            "ordinary_min_completions",
            "censoring",
            "deadline_censoring",
            "coverage",
            "mc_error_fraction",
            "block_sensitivity_rule",
            "residual_rule",
            "model_b",
            "primary_interval",
        }
        if isinstance(payload, Mapping) and "primary_interval" not in payload:
            raise ValueError(
                "uncertainty_policy has no primary_interval: it was frozen before the per-seed t "
                "interval became the primary FINAL interval (DR-5 section 3) and is refused; "
                "no default is assumed"
            )
        _require_exact_keys(payload, expected_root_keys, "uncertainty_policy")
        return cls(
            schema_version=payload["schema_version"],
            bootstrap_repetitions=payload["bootstrap_repetitions"],
            base_seed=payload["base_seed"],
            primary_block_size=payload["primary_block_size"],
            sensitivity_block_sizes=tuple(payload["sensitivity_block_sizes"])
            if isinstance(payload["sensitivity_block_sizes"], (list, tuple))
            else payload["sensitivity_block_sizes"],
            interval_level=payload["interval_level"],
            quantile_method=payload["quantile_method"],
            min_clusters_for_decision=payload["min_clusters_for_decision"],
            min_usable_fraction=payload["min_usable_fraction"],
            thresholds=payload["thresholds"],
            near_zero=payload["near_zero"],
            tail=payload["tail"],
            ordinary_min_completions=payload["ordinary_min_completions"],
            censoring=payload["censoring"],
            deadline_censoring=payload["deadline_censoring"],
            coverage=payload["coverage"],
            mc_error_fraction=payload["mc_error_fraction"],
            block_sensitivity_rule=payload["block_sensitivity_rule"],
            residual_rule=payload["residual_rule"],
            model_b=payload["model_b"],
            primary_interval=payload["primary_interval"],
        )


@dataclass(frozen=True, slots=True)
class RunBlocks:
    """Block decomposition of a single run within a cell."""

    run_id: str
    cell_key: tuple[str, ...]
    blocks: tuple[tuple[int, ...], ...]

    def __post_init__(self) -> None:
        if not isinstance(self.run_id, str) or not self.run_id.strip():
            raise ValueError(f"run_id must be a non-empty string, got {self.run_id!r}")
        if (
            not isinstance(self.cell_key, tuple)
            or not self.cell_key
            or any(not isinstance(part, str) or not part.strip() for part in self.cell_key)
        ):
            raise ValueError(
                f"cell_key must be a non-empty tuple of non-empty strings, got {self.cell_key!r}"
            )
        if not isinstance(self.blocks, tuple) or not self.blocks:
            raise ValueError("blocks must be a non-empty tuple of non-empty index tuples")
        seen: set[int] = set()
        for blk in self.blocks:
            if not isinstance(blk, tuple) or not blk:
                raise ValueError("Each block in RunBlocks must be a non-empty tuple of ints")
            for idx in blk:
                _require_strict_int(idx, "record_index", min_value=0)
                if idx in seen:
                    raise ValueError(
                        f"Duplicate record index {idx} in RunBlocks for run_id={self.run_id!r}"
                    )
                seen.add(idx)


def build_run_blocks(
    run_id: str,
    cell_key: tuple[str, ...] | Sequence[str],
    ordered_indices: Sequence[int],
    *,
    block_size: int,
    group_keys: Sequence[str | None] | None = None,
) -> RunBlocks:
    """Partition ordered record indices of one run into consecutive disjoint blocks.

    If ``group_keys`` is supplied, contiguous non-None groups are never split across
    a block boundary (the current block extends to the end of that group), and any
    non-contiguous repetition of a group key raises ``ValueError``.
    """
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError(f"run_id must be a non-empty string, got {run_id!r}")
    if not isinstance(cell_key, (tuple, list)) or not cell_key:
        raise ValueError("cell_key must be a non-empty sequence of strings")
    cell_key_tuple = tuple(str(x) for x in cell_key)
    _require_strict_int(block_size, "block_size", min_value=1)

    indices = tuple(
        _require_strict_int(x, "ordered_indices[]", min_value=0) for x in ordered_indices
    )
    if not indices:
        raise ValueError(f"Cannot build_run_blocks for empty ordered_indices in run {run_id!r}")
    if len(set(indices)) != len(indices):
        raise ValueError(f"ordered_indices contains duplicate record index in run {run_id!r}")

    n = len(indices)
    if group_keys is not None:
        if len(group_keys) != n:
            raise ValueError(f"group_keys length {len(group_keys)} != ordered_indices length {n}")
        finished_groups: set[str] = set()
        prev_key: str | None = None
        for gk in group_keys:
            if gk is not None:
                if not isinstance(gk, str) or not gk.strip():
                    raise ValueError(f"Invalid group_key {gk!r}")
                if gk != prev_key and gk in finished_groups:
                    raise ValueError(f"Non-contiguous group_key {gk!r} in run {run_id!r}")
            if prev_key is not None and gk != prev_key:
                finished_groups.add(prev_key)
            prev_key = gk

    blocks: list[tuple[int, ...]] = []
    start = 0
    while start < n:
        end = min(start + block_size, n)
        if group_keys is not None and end < n:
            boundary_gk = group_keys[end - 1]
            if boundary_gk is not None:
                while end < n and group_keys[end] == boundary_gk:
                    end += 1
        blocks.append(indices[start:end])
        start = end

    return RunBlocks(run_id=run_id, cell_key=cell_key_tuple, blocks=tuple(blocks))


def derive_bootstrap_seed(base_seed: int, *parts: str) -> int:
    """Derive a deterministic 64-bit integer seed from base_seed and string parts."""
    _require_strict_int(base_seed, "base_seed", min_value=0)
    material = ":".join([str(base_seed), *(str(p) for p in parts)]).encode("utf-8")
    return int(hashlib.sha256(material).hexdigest()[:16], 16)


@dataclass(frozen=True, slots=True)
class Resample:
    """One two-stage hierarchical bootstrap draw: k (run_id, block_positions) pairs."""

    draws: tuple[tuple[str, tuple[int, ...]], ...]


def _validate_run_blocks_collection(
    run_block_indices: Sequence[RunBlocks],
) -> tuple[RunBlocks, ...]:
    if not isinstance(run_block_indices, (tuple, list)) or not run_block_indices:
        raise ValueError("run_block_indices must be a non-empty sequence of RunBlocks")
    for rb in run_block_indices:
        if not isinstance(rb, RunBlocks):
            raise ValueError(f"Expected RunBlocks instance, got {type(rb).__name__}")  # noqa: TRY004
    first_cell = run_block_indices[0].cell_key
    seen_runs: set[str] = set()
    for rb in run_block_indices:
        if rb.cell_key != first_cell:
            raise ValueError(
                f"Mixed cell_key in hierarchical resampling: {rb.cell_key!r} vs {first_cell!r}"
            )
        if rb.run_id in seen_runs:
            raise ValueError(f"Duplicate run_id {rb.run_id!r} in run_block_indices")
        seen_runs.add(rb.run_id)
    return tuple(sorted(run_block_indices, key=lambda r: r.run_id))


def hierarchical_indices(
    run_block_indices: Sequence[RunBlocks],
    *,
    seed: int,
    repetitions: int,
) -> tuple[Resample, ...]:
    """Generate two-stage hierarchical bootstrap draws (runs with replacement, then blocks with replacement)."""
    sorted_runs = _validate_run_blocks_collection(run_block_indices)
    _require_strict_int(seed, "seed", min_value=0)
    _require_strict_int(repetitions, "repetitions", min_value=1)

    k = len(sorted_runs)
    rng = random.Random(seed)
    resamples: list[Resample] = []
    for _ in range(repetitions):
        drawn_entries: list[tuple[str, tuple[int, ...]]] = []
        for _ in range(k):
            chosen_run = sorted_runs[rng.randrange(k)]
            m_r = len(chosen_run.blocks)
            block_positions = tuple(rng.randrange(m_r) for _ in range(m_r))
            drawn_entries.append((chosen_run.run_id, block_positions))
        resamples.append(Resample(draws=tuple(drawn_entries)))
    return tuple(resamples)


class _ExpandedIndices(tuple):
    """Tuple of expanded record indices carrying block-position metadata for O(m_r) block aggregation."""

    block_positions: tuple[int, ...]
    run_blocks: RunBlocks


def expand(
    resample_draw: tuple[str, tuple[int, ...]],
    runs: Mapping[str, RunBlocks],
) -> tuple[int, ...]:
    """Expand a single (run_id, block_positions) draw into its flat tuple of record indices."""
    run_id, block_positions = resample_draw
    if run_id not in runs:
        raise ValueError(f"Unknown run_id {run_id!r} in expand()")
    rb = runs[run_id]
    n_blocks = len(rb.blocks)
    out: list[int] = []
    for pos in block_positions:
        if pos < 0 or pos >= n_blocks:
            raise ValueError(
                f"Block position {pos} out of range [0, {n_blocks}) for run {run_id!r}"
            )
        out.extend(rb.blocks[pos])
    res = _ExpandedIndices(out)
    res.block_positions = tuple(block_positions)
    res.run_blocks = rb
    return res


def hyndman_fan_type7_quantile(values: Sequence[float], q: float) -> float:
    """Compute the Hyndman-Fan type 7 sample quantile (continuous piece-wise linear with p_k = (k-1)/(n-1))."""
    if not values:
        raise ValueError("Cannot compute quantile of empty sequence")
    _require_strict_float(q, "q", min_value=0.0, max_value=1.0)
    sorted_vals = sorted(float(v) for v in values)
    for v in sorted_vals:
        if not math.isfinite(v):
            raise ValueError(f"Non-finite value {v!r} in quantile input")
    n = len(sorted_vals)
    if n == 1:
        return sorted_vals[0]
    pos = q * (n - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] + frac * (sorted_vals[hi] - sorted_vals[lo])


@dataclass(frozen=True, slots=True)
class IntervalSummary:
    """Summary of a hierarchical bootstrap confidence interval for one statistic."""

    point: float | None
    lower: float | None
    upper: float | None
    level: float
    n_clusters: int
    n_requested: int
    n_usable: int
    degenerate: bool
    flags: tuple[str, ...]
    block_size: int = DEFAULT_PRIMARY_BLOCK_SIZE
    seed: int = DEFAULT_BASE_SEED

    @property
    def half_width(self) -> float | None:
        if self.lower is None or self.upper is None:
            return None
        return 0.5 * (self.upper - self.lower)

    def to_dict(self) -> dict[str, Any]:
        return {
            "point": self.point,
            "lower": self.lower,
            "upper": self.upper,
            "half_width": self.half_width,
            "level": self.level,
            "n_clusters": self.n_clusters,
            "n_requested": self.n_requested,
            "n_usable": self.n_usable,
            "degenerate": self.degenerate,
            "block_size": self.block_size,
            "seed": self.seed,
            "flags": list(self.flags),
        }


def _ensure_finite_or_none(val: float | None, name: str) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(f"Statistic {name!r} returned non-numeric value {val!r}")  # noqa: TRY004
    fval = float(val)
    if not math.isfinite(fval):
        raise ValueError(f"Statistic {name!r} returned non-finite value {val!r}")
    return fval


def paired_bootstrap(
    runs: Sequence[RunBlocks],
    statistics: Mapping[str, Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]],
    *,
    policy: UncertaintyPolicy | None = None,
    seed: int = DEFAULT_BASE_SEED,
    block_size: int | None = None,
) -> dict[str, IntervalSummary]:
    """Evaluate one or more paired statistics on shared two-stage hierarchical resamples."""
    pol = policy or UncertaintyPolicy.default()
    sorted_runs = _validate_run_blocks_collection(runs)
    if not isinstance(statistics, Mapping) or not statistics:
        raise ValueError("statistics must be a non-empty mapping of name -> callable")

    effective_block_size = block_size if block_size is not None else pol.primary_block_size
    k = len(sorted_runs)
    n_req = pol.bootstrap_repetitions
    alpha = 1.0 - pol.interval_level
    q_lo = 0.5 * alpha
    q_hi = 1.0 - 0.5 * alpha

    runs_map = {rb.run_id: rb for rb in sorted_runs}
    # Full-sample canonical expanded draw
    full_sample_draw: tuple[tuple[str, tuple[int, ...]], ...] = tuple(
        (rb.run_id, expand((rb.run_id, tuple(range(len(rb.blocks)))), runs_map))
        for rb in sorted_runs
    )

    points: dict[str, float | None] = {}
    for name, fn in statistics.items():
        points[name] = _ensure_finite_or_none(fn(full_sample_draw), name)

    # Check cluster count before bootstrap interval reporting
    if k < pol.min_clusters_for_decision:
        out_insufficient: dict[str, IntervalSummary] = {}
        for name in statistics:
            out_insufficient[name] = IntervalSummary(
                point=points[name],
                lower=None,
                upper=None,
                level=pol.interval_level,
                n_clusters=k,
                n_requested=n_req,
                n_usable=0,
                degenerate=False,
                flags=("INSUFFICIENT_CLUSTERS",),
                block_size=effective_block_size,
                seed=seed,
            )
        return out_insufficient

    resamples = hierarchical_indices(sorted_runs, seed=seed, repetitions=n_req)
    draws_by_stat: dict[str, list[float]] = {name: [] for name in statistics}

    for res in resamples:
        expanded_draw: tuple[tuple[str, tuple[int, ...]], ...] = tuple(
            (run_id, expand((run_id, bpos), runs_map)) for run_id, bpos in res.draws
        )
        for name, fn in statistics.items():
            val = _ensure_finite_or_none(fn(expanded_draw), name)
            if val is not None:
                draws_by_stat[name].append(val)

    min_usable_count = math.ceil(pol.min_usable_fraction * n_req - 1e-12)
    results: dict[str, IntervalSummary] = {}
    for name in statistics:
        usable_vals = draws_by_stat[name]
        n_usable = len(usable_vals)
        flags: list[str] = []
        if k == 3:
            flags.append("FEW_CLUSTERS_COVERAGE_NOT_GUARANTEED")
        if n_usable < min_usable_count:
            flags.append("LOW_USABLE_RESAMPLES")

        if n_usable == 0:
            lower = None
            upper = None
            degenerate = True
            flags.append("DEGENERATE_UNCERTAINTY")
        else:
            lower = hyndman_fan_type7_quantile(usable_vals, q_lo)
            upper = hyndman_fan_type7_quantile(usable_vals, q_hi)
            degenerate = abs(upper - lower) <= 1e-15
            if degenerate:
                flags.append("DEGENERATE_UNCERTAINTY")

        results[name] = IntervalSummary(
            point=points[name],
            lower=lower,
            upper=upper,
            level=pol.interval_level,
            n_clusters=k,
            n_requested=n_req,
            n_usable=n_usable,
            degenerate=degenerate,
            flags=tuple(dict.fromkeys(flags)),
            block_size=effective_block_size,
            seed=seed,
        )
    return results


def classify_interval(
    summary: IntervalSummary,
    *,
    lower_bound: float,
    upper_bound: float,
    policy: UncertaintyPolicy | None = None,
    extra_flags: Sequence[str] = (),
    boundary_probability: bool = False,
    min_run_n: int | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Classify an error IntervalSummary against [lower_bound, upper_bound] per §5.1 and D6-A2."""
    _ = policy or UncertaintyPolicy.default()
    _ = boundary_probability, min_run_n
    _require_strict_float(lower_bound, "lower_bound")
    _require_strict_float(upper_bound, "upper_bound")
    if lower_bound > upper_bound:
        raise ValueError(f"lower_bound ({lower_bound}) > upper_bound ({upper_bound})")

    merged_flags = list(dict.fromkeys([*summary.flags, *extra_flags]))
    is_degenerate = bool(summary.degenerate or "DEGENERATE_UNCERTAINTY" in merged_flags)
    if is_degenerate and "DEGENERATE_UNCERTAINTY" not in merged_flags:
        merged_flags.append("DEGENERATE_UNCERTAINTY")

    has_blocking_flag = any(f in BLOCKING_INTERVAL_FLAGS for f in merged_flags)
    has_non_deg_blocking = any(f in NON_DEGENERATE_BLOCKING_FLAGS for f in merged_flags)

    if summary.lower is None or summary.upper is None or summary.point is None:
        if "MISSING_INTERVAL_BOUNDS" not in merged_flags and not has_blocking_flag:
            merged_flags.append("MISSING_INTERVAL_BOUNDS")
        return "INCONCLUSIVE", tuple(dict.fromkeys(merged_flags))

    lo = summary.lower
    hi = summary.upper

    if lo >= lower_bound and hi <= upper_bound:
        geo_label = "PASS"
        geo_reason = "INTERVAL_WITHIN_THRESHOLD"
    elif hi < lower_bound or lo > upper_bound:
        geo_label = "FAIL"
        geo_reason = "INTERVAL_OUTSIDE_THRESHOLD"
    else:
        geo_label = "INCONCLUSIVE"
        geo_reason = "STRADDLES_THRESHOLD"

    # D6-A2(a): Zero-width interval wholly outside tolerance -> FAIL when no non-degenerate blocking flag is present
    if geo_label == "FAIL" and not has_non_deg_blocking:
        return "FAIL", tuple(dict.fromkeys([*merged_flags, geo_reason]))

    # D6-A2(b): Any degenerate interval inside or straddling tolerance (including boundary probabilities) -> INCONCLUSIVE
    if has_blocking_flag:
        return "INCONCLUSIVE", tuple(dict.fromkeys([*merged_flags, geo_reason]))

    return geo_label, tuple(dict.fromkeys([*merged_flags, geo_reason]))


def _beta_continued_fraction(a: float, b: float, x: float) -> float:
    """Continued fraction of the incomplete beta function (modified Lentz algorithm)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < tiny:
        d = tiny
    d = 1.0 / d
    h = d
    for m in range(1, 1001):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < tiny:
            d = tiny
        c = 1.0 + aa / c
        if abs(c) < tiny:
            c = tiny
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            return h
    raise ArithmeticError("incomplete beta continued fraction did not converge")


def _regularized_incomplete_beta(a: float, b: float, x: float, one_minus_x: float) -> float:
    """I_x(a, b); ``one_minus_x`` is passed separately so that it is not lost to cancellation."""
    if x <= 0.0:
        return 0.0
    if one_minus_x <= 0.0:
        return 1.0
    log_front = (
        a * math.log(x)
        + b * math.log(one_minus_x)
        - (math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b))
    )
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(log_front) * _beta_continued_fraction(a, b, x) / a
    return 1.0 - math.exp(log_front) * _beta_continued_fraction(b, a, one_minus_x) / b


def _student_t_upper_tail(t: float, df: int) -> float:
    """P(T_df > t) for t >= 0."""
    denom = df + t * t
    return 0.5 * _regularized_incomplete_beta(0.5 * df, 0.5, df / denom, t * t / denom)


def student_t_quantile(p: float, df: int) -> float:
    """Quantile of Student's t with ``df`` degrees of freedom, in pure Python.

    The analysis lock has no SciPy. The upper tail is computed with the regularized incomplete
    beta function and inverted by bisection on the tail probability.
    """
    _require_strict_float(p, "p", min_value=0.0, max_value=1.0, strict_bounds=True)
    _require_strict_int(df, "df", min_value=1)
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -student_t_quantile(1.0 - p, df)
    target_tail = 1.0 - p
    lo, hi = 0.0, 1.0
    while _student_t_upper_tail(hi, df) > target_tail:
        lo, hi = hi, hi * 2.0
        if hi > 1e300:
            raise ArithmeticError("student_t_quantile bracket did not close")
    for _ in range(400):
        mid = 0.5 * (lo + hi)
        if mid in (lo, hi):
            break
        if _student_t_upper_tail(mid, df) > target_tail:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def per_seed_t_interval(
    errors_by_run: Mapping[str, float],
    *,
    policy: UncertaintyPolicy | None = None,
    final_cell: bool = False,
) -> IntervalSummary:
    """Primary FINAL interval (DR-5 R5.3-R5.4): mean per-run error +- t * s / sqrt(q).

    ``errors_by_run`` maps each usable run to its error e_r (DR-5 R5.1-R5.2). With q runs the
    interval is e_bar +- t_{(1 + level) / 2; q - 1} * s / sqrt(q), s being the sample standard
    deviation. q below ``min_clusters_for_decision`` gives ``INSUFFICIENT_CLUSTERS`` and no bounds.
    For a FINAL cell, q < 6 adds the non-blocking flag ``FEWER_THAN_SIX_RUNS``. A zero standard
    deviation is reported as ``DEGENERATE_UNCERTAINTY`` and handled by ``classify_interval``.
    """
    pol = policy or UncertaintyPolicy.default()
    if not isinstance(errors_by_run, Mapping):
        raise ValueError("errors_by_run must be a mapping of run_id to error")  # noqa: TRY004
    errors: list[float] = []
    for run_id in sorted(errors_by_run):
        if not isinstance(run_id, str) or not run_id:
            raise ValueError(f"run ids must be non-empty strings, got {run_id!r}")
        errors.append(_require_strict_float(errors_by_run[run_id], f"error[{run_id}]"))
    q = len(errors)
    point = math.fsum(errors) / q if q else None
    flags: list[str] = []
    if final_cell and q < FINAL_RUNS_PER_CELL:
        flags.append("FEWER_THAN_SIX_RUNS")
    if q < pol.min_clusters_for_decision:
        return IntervalSummary(
            point=point,
            lower=None,
            upper=None,
            level=pol.interval_level,
            n_clusters=q,
            n_requested=q,
            n_usable=0,
            degenerate=False,
            flags=("INSUFFICIENT_CLUSTERS", *flags),
        )
    assert point is not None
    variance = math.fsum((e - point) ** 2 for e in errors) / (q - 1)
    half_width = (
        student_t_quantile(0.5 + 0.5 * pol.interval_level, q - 1) * math.sqrt(variance / q)
    )
    degenerate = half_width <= 1e-15
    if degenerate:
        flags.append("DEGENERATE_UNCERTAINTY")
    return IntervalSummary(
        point=point,
        lower=point - half_width,
        upper=point + half_width,
        level=pol.interval_level,
        n_clusters=q,
        n_requested=q,
        n_usable=q,
        degenerate=degenerate,
        flags=tuple(flags),
    )


def reblock_runs(
    runs: Sequence[RunBlocks],
    *,
    block_size: int,
    group_keys_by_run: Mapping[str, Sequence[str | None]] | None = None,
) -> tuple[RunBlocks, ...]:
    """Re-partition existing RunBlocks into a new block_size while preserving record order."""
    out: list[RunBlocks] = []
    for rb in runs:
        ordered_indices = tuple(idx for blk in rb.blocks for idx in blk)
        gks = group_keys_by_run.get(rb.run_id) if group_keys_by_run is not None else None
        out.append(
            build_run_blocks(
                rb.run_id,
                rb.cell_key,
                ordered_indices,
                block_size=block_size,
                group_keys=gks,
            )
        )
    return tuple(out)


def classify_metric_with_sensitivity(
    *,
    primary_label: str,
    primary_reasons: Sequence[str],
    sensitivity_labels: Mapping[int, str],
) -> tuple[str, tuple[str, ...]]:
    """Apply §5.7 block-size sensitivity rule (D6): only primary PASS is downgraded if sensitivity differs."""
    reasons = list(primary_reasons)
    if primary_label == "PASS" and any(lbl != "PASS" for lbl in sensitivity_labels.values()):
        reasons.append("BLOCK_SIZE_SENSITIVE")
        return "INCONCLUSIVE", tuple(dict.fromkeys(reasons))
    return primary_label, tuple(dict.fromkeys(reasons))


def evaluate_near_zero_or_relative_metric(
    runs: Sequence[RunBlocks],
    *,
    observed_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    predicted_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    metric_kind: str,
    completions_by_run: Mapping[str, int] | None = None,
    unresolved_by_run: Mapping[str, int] | None = None,
    mc_se_s: float | None = None,
    policy: UncertaintyPolicy | None = None,
    seed: int = DEFAULT_BASE_SEED,
    cell_id: str | None = None,
    run_sensitivity: bool = False,
    completion_floor: int | None = None,
) -> dict[str, Any]:
    """Evaluate a mean or p95/p99 metric under §5.2 near-zero rules, §5.3 count rules, §5.4 censoring, and §3.4 MC error.

    ``completion_floor`` is the **ordinary** floor (mean, p95, on-time probability; v4 callers:
    ``v4_ordinary_completion_floor``, record 1 §6.2) and replaces the policy's ordinary floor;
    ``None`` keeps the frozen policy value. When ``evaluate_tail_p99_metric`` calls this function it
    passes its p99 floor here, which is at least the ordinary floor.
    """
    pol = policy or UncertaintyPolicy.default()
    min_comp_floor = (
        int(pol.ordinary_min_completions)
        if completion_floor is None
        else _require_strict_int(completion_floor, "completion_floor", min_value=1)
    )
    if metric_kind not in ("mean", "p95", "p99"):
        raise ValueError(f"Unsupported metric_kind {metric_kind!r}")

    sorted_runs = _validate_run_blocks_collection(runs)
    runs_map = {rb.run_id: rb for rb in sorted_runs}
    full_sample_draw: tuple[tuple[str, tuple[int, ...]], ...] = tuple(
        (rb.run_id, expand((rb.run_id, tuple(range(len(rb.blocks)))), runs_map))
        for rb in sorted_runs
    )
    obs_full = _ensure_finite_or_none(observed_fn(full_sample_draw), f"observed_{metric_kind}")
    pred_full = _ensure_finite_or_none(predicted_fn(full_sample_draw), f"predicted_{metric_kind}")

    cutoff_s = float(pol.near_zero["reference_cutoff_s"])
    near_zero_ref = bool(obs_full is not None and abs(obs_full) < cutoff_s)

    _last_obs: list[Any] = [None, None]
    _last_pred: list[Any] = [None, None]

    def _memo_obs(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        if _last_obs[0] is draws:
            return _last_obs[1]
        val = observed_fn(draws)
        _last_obs[0] = draws
        _last_obs[1] = val
        return val

    def _memo_pred(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        if _last_pred[0] is draws:
            return _last_pred[1]
        val = predicted_fn(draws)
        _last_pred[0] = draws
        _last_pred[1] = val
        return val

    if near_zero_ref:
        tolerance_kind = "absolute_s"
        tolerance = float(pol.near_zero[f"{metric_kind}_s"])

        def error_fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
            o = _memo_obs(draws)
            p = _memo_pred(draws)
            if o is None or p is None:
                return None
            return float(p) - float(o)

    else:
        tolerance_kind = "relative"
        tolerance = float(pol.thresholds[metric_kind])

        def error_fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
            o = _memo_obs(draws)
            p = _memo_pred(draws)
            if o is None or p is None or abs(float(o)) <= 1e-15:
                return None
            return (float(p) - float(o)) / float(o)

    extra_flags: list[str] = []
    if completions_by_run is not None and any(
        completions_by_run.get(rb.run_id, 0) < min_comp_floor for rb in sorted_runs
    ):
        extra_flags.append("INSUFFICIENT_COMPLETIONS")

    if unresolved_by_run is not None and completions_by_run is not None:
        for rb in sorted_runs:
            n_comp = completions_by_run.get(rb.run_id, 0)
            n_unres = unresolved_by_run.get(rb.run_id, 0)
            n_tot = n_comp + n_unres
            if n_tot > 0:
                share = n_unres / n_tot
                if (
                    metric_kind == "mean"
                    and share > float(pol.censoring["mean_max_censored_share"]) + 1e-12
                ):
                    extra_flags.append("CENSORED_MEAN")
                elif (metric_kind == "p95" and share >= (1.0 - 0.95 - 1e-12)) or (
                    metric_kind == "p99" and share >= (1.0 - 0.99 - 1e-12)
                ):
                    extra_flags.append("CENSORED_TAIL")

    if mc_se_s is not None and obs_full is not None:
        abs_tol_s = tolerance if near_zero_ref else tolerance * abs(obs_full)
        if mc_se_s > pol.mc_error_fraction * abs_tol_s:
            extra_flags.append("MC_ERROR_NOT_NEGLIGIBLE")

    boot_res = paired_bootstrap(
        sorted_runs,
        {"error": error_fn, "observed": _memo_obs, "predicted": _memo_pred},
        policy=pol,
        seed=seed,
        block_size=pol.primary_block_size,
    )
    err_summary = boot_res["error"]
    primary_label, primary_reasons = classify_interval(
        err_summary,
        lower_bound=-tolerance,
        upper_bound=tolerance,
        policy=pol,
        extra_flags=extra_flags,
    )

    sens_intervals: dict[int, dict[str, Any]] = {}
    sens_labels: dict[int, str] = {}
    if run_sensitivity:
        cid = cell_id or ":".join(sorted_runs[0].cell_key)
        for b_sens in pol.sensitivity_block_sizes:
            reblocked = reblock_runs(sorted_runs, block_size=b_sens)
            s_seed = derive_bootstrap_seed(pol.base_seed, cid, f"b={b_sens}")
            s_boot = paired_bootstrap(
                reblocked,
                {"error": error_fn},
                policy=pol,
                seed=s_seed,
                block_size=b_sens,
            )["error"]
            s_lbl, _ = classify_interval(
                s_boot,
                lower_bound=-tolerance,
                upper_bound=tolerance,
                policy=pol,
                extra_flags=extra_flags,
            )
            sens_labels[b_sens] = s_lbl
            sens_intervals[b_sens] = s_boot.to_dict()

    final_label, final_reasons = classify_metric_with_sensitivity(
        primary_label=primary_label,
        primary_reasons=primary_reasons,
        sensitivity_labels=sens_labels,
    )

    return {
        "metric_kind": metric_kind,
        "observed_point": obs_full,
        "predicted_point": pred_full,
        "near_zero_reference": near_zero_ref,
        "tolerance_kind": tolerance_kind,
        "tolerance": tolerance,
        "interval": err_summary,
        "observed_interval": boot_res["observed"],
        "predicted_interval": boot_res["predicted"],
        "label": final_label,
        "reasons": final_reasons,
        "sensitivity_labels": sens_labels,
        "sensitivity_intervals": sens_intervals,
    }


def evaluate_tail_p99_metric(
    runs: Sequence[RunBlocks],
    *,
    observed_p99_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    predicted_p99_fn: Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None],
    is_tail_cell: bool,
    completions_by_run: Mapping[str, int],
    unresolved_by_run: Mapping[str, int],
    mc_se_s: float | None = None,
    policy: UncertaintyPolicy | None = None,
    seed: int = DEFAULT_BASE_SEED,
    cell_id: str | None = None,
    run_sensitivity: bool = False,
    completion_floor: int | None = None,
) -> dict[str, Any]:
    """Evaluate p99 under §5.3 tail eligibility/precision rules and §5.4 censoring rules.

    ``completion_floor`` is the **p99** floor (v4 callers: ``v4_p99_completion_floor``, record 1
    §6.2) and replaces the policy's tail floor; ``None`` keeps the frozen policy value.
    """
    pol = policy or UncertaintyPolicy.default()
    sorted_runs = _validate_run_blocks_collection(runs)
    runs_map = {rb.run_id: rb for rb in sorted_runs}
    full_sample_draw: tuple[tuple[str, tuple[int, ...]], ...] = tuple(
        (rb.run_id, expand((rb.run_id, tuple(range(len(rb.blocks)))), runs_map))
        for rb in sorted_runs
    )
    obs_full = _ensure_finite_or_none(observed_p99_fn(full_sample_draw), "observed_p99")
    pred_full = _ensure_finite_or_none(predicted_p99_fn(full_sample_draw), "predicted_p99")

    if not is_tail_cell:
        return {
            "metric_kind": "p99",
            "is_tail_cell": False,
            "observed_point": obs_full,
            "predicted_point": pred_full,
            "near_zero_reference": False,
            "tolerance_kind": "none",
            "tolerance": None,
            "interval": None,
            "observed_interval": None,
            "observed_relative_half_width": None,
            "label": "NOT_TAIL_CELL",
            "reasons": ("NOT_TAIL_CELL",),
            "sensitivity_labels": {},
            "sensitivity_intervals": {},
        }

    base_res = evaluate_near_zero_or_relative_metric(
        sorted_runs,
        observed_fn=observed_p99_fn,
        predicted_fn=predicted_p99_fn,
        metric_kind="p99",
        completions_by_run=completions_by_run,
        unresolved_by_run=unresolved_by_run,
        mc_se_s=mc_se_s,
        policy=pol,
        seed=seed,
        cell_id=cell_id,
        run_sensitivity=False,
        completion_floor=completion_floor,
    )

    count_censor_flags: list[str] = [
        f
        for f in base_res["reasons"]
        if f in ("INSUFFICIENT_COMPLETIONS", "CENSORED_TAIL", "MC_ERROR_NOT_NEGLIGIBLE")
    ]
    min_tail_comp = (
        int(pol.tail["min_completions_per_run"])
        if completion_floor is None
        else _require_strict_int(completion_floor, "completion_floor", min_value=1)
    )
    if (
        any(completions_by_run.get(rb.run_id, 0) < min_tail_comp for rb in sorted_runs)
        and "INSUFFICIENT_COMPLETIONS" not in count_censor_flags
    ):
        count_censor_flags.append("INSUFFICIENT_COMPLETIONS")

    max_rel_hw = float(pol.tail["max_p99_relative_half_width"])
    obs_interval: IntervalSummary = base_res["observed_interval"]
    obs_rel_hw: float | None = None
    tail_flags: list[str] = list(count_censor_flags)
    if (
        obs_full is not None
        and abs(obs_full) > 1e-15
        and obs_interval.lower is not None
        and obs_interval.upper is not None
    ):
        obs_rel_hw = (obs_interval.upper - obs_interval.lower) / (2.0 * abs(obs_full))
        if obs_rel_hw > max_rel_hw + 1e-12:
            tail_flags.append("INSUFFICIENT_TAIL_PRECISION")
    else:
        tail_flags.append("INSUFFICIENT_TAIL_PRECISION")

    err_summary: IntervalSummary = base_res["interval"]
    tol = float(base_res["tolerance"])
    lbl, reasons = classify_interval(
        err_summary,
        lower_bound=-tol,
        upper_bound=tol,
        policy=pol,
        extra_flags=tail_flags,
    )

    sens_labels: dict[int, str] = {}
    sens_intervals: dict[int, dict[str, Any]] = {}
    if run_sensitivity:
        cid = cell_id or ":".join(sorted_runs[0].cell_key)
        near_zero_ref = bool(base_res["near_zero_reference"])

        _last_tail_obs: list[Any] = [None, None]

        def _memo_tail_obs(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
            if _last_tail_obs[0] is draws:
                return _last_tail_obs[1]
            val = observed_p99_fn(draws)
            _last_tail_obs[0] = draws
            _last_tail_obs[1] = val
            return val

        def _tail_err_fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
            o = _memo_tail_obs(draws)
            p = predicted_p99_fn(draws)
            if o is None or p is None:
                return None
            if near_zero_ref:
                return float(p) - float(o)
            if abs(float(o)) <= 1e-15:
                return None
            return (float(p) - float(o)) / float(o)

        for b_sens in pol.sensitivity_block_sizes:
            reblocked = reblock_runs(sorted_runs, block_size=b_sens)
            s_seed = derive_bootstrap_seed(pol.base_seed, cid, f"b={b_sens}")
            s_boot = paired_bootstrap(
                reblocked,
                {"error": _tail_err_fn, "observed": _memo_tail_obs},
                policy=pol,
                seed=s_seed,
                block_size=b_sens,
            )
            s_flags = list(count_censor_flags)
            s_obs = s_boot["observed"]
            if (
                obs_full is not None
                and abs(obs_full) > 1e-15
                and s_obs.lower is not None
                and s_obs.upper is not None
            ):
                s_hw = (s_obs.upper - s_obs.lower) / (2.0 * abs(obs_full))
                if s_hw > max_rel_hw + 1e-12:
                    s_flags.append("INSUFFICIENT_TAIL_PRECISION")
            else:
                s_flags.append("INSUFFICIENT_TAIL_PRECISION")
            s_lbl, _ = classify_interval(
                s_boot["error"],
                lower_bound=-tol,
                upper_bound=tol,
                policy=pol,
                extra_flags=s_flags,
            )
            sens_labels[b_sens] = s_lbl
            sens_intervals[b_sens] = s_boot["error"].to_dict()

    final_lbl, final_reasons = classify_metric_with_sensitivity(
        primary_label=lbl,
        primary_reasons=reasons,
        sensitivity_labels=sens_labels,
    )

    return {
        **base_res,
        "is_tail_cell": True,
        "observed_relative_half_width": obs_rel_hw,
        "label": final_lbl,
        "reasons": final_reasons,
        "sensitivity_labels": sens_labels,
        "sensitivity_intervals": sens_intervals,
    }


def classify_deadline_with_censoring(
    lower_bound_error_summary: IntervalSummary,
    upper_bound_error_summary: IntervalSummary,
    *,
    policy: UncertaintyPolicy | None = None,
    extra_flags: Sequence[str] = (),
    boundary_probability_lower: bool = False,
    boundary_probability_upper: bool = False,
    min_run_n: int | None = None,
) -> tuple[str, tuple[str, ...]]:
    """Classify a deadline probability error under §5.4 both-bounds censoring rule (D8) and D6-A2."""
    pol = policy or UncertaintyPolicy.default()
    tol = float(pol.thresholds["deadline"])
    lbl_lo, rsn_lo = classify_interval(
        lower_bound_error_summary,
        lower_bound=-tol,
        upper_bound=tol,
        policy=pol,
        extra_flags=extra_flags,
        boundary_probability=boundary_probability_lower,
        min_run_n=min_run_n,
    )
    lbl_hi, rsn_hi = classify_interval(
        upper_bound_error_summary,
        lower_bound=-tol,
        upper_bound=tol,
        policy=pol,
        extra_flags=extra_flags,
        boundary_probability=boundary_probability_upper,
        min_run_n=min_run_n,
    )
    merged_reasons = list(dict.fromkeys([*rsn_lo, *rsn_hi]))
    if lbl_lo == "PASS" and lbl_hi == "PASS":
        return "PASS", tuple(merged_reasons)
    if lbl_lo == "FAIL" and lbl_hi == "FAIL":
        return "FAIL", tuple(merged_reasons)
    if lbl_lo != lbl_hi:
        merged_reasons.append("DEADLINE_CENSORING_BOUNDS_DISAGREE")
    return "INCONCLUSIVE", tuple(dict.fromkeys(merged_reasons))


def combine_metric_labels(
    labels: Mapping[str, str],
    *,
    residual_flagged: bool = False,
) -> str:
    """Combine per-metric labels into a cell/model label per §5.6."""
    vals = list(labels.values())
    if any(v == "FAIL" for v in vals):
        return "NOT_ADEQUATE"
    for v in vals:
        if v in ("UNSUPPORTED_S0", "UNSUPPORTED_STATE_CONTRACT") or v.startswith("NOT_APPLICABLE_"):
            return v
    applicable = [v for v in vals if v not in ("NOT_APPLICABLE", "NOT_TAIL_CELL")]
    if not applicable:
        return "NOT_APPLICABLE"
    if all(v == "PASS" for v in applicable) and not residual_flagged:
        return "ADEQUATE_IN_DECLARED_REGION"
    return "INCONCLUSIVE"


def evaluate_residual_pattern_rule(
    ordered_strata_replicate_biases: Sequence[tuple[str, Sequence[tuple[float, int]]]],
    *,
    policy: UncertaintyPolicy | None = None,
) -> dict[str, Any]:
    """Check §4/D9 residual rule: >=2 replicates with same-sign relative bias >10% in adjacent strata with n>=100."""
    pol = policy or UncertaintyPolicy.default()
    min_rep = int(pol.residual_rule["min_replicates"])
    bias_thr = float(pol.residual_rule["bias_threshold"])
    min_n = int(pol.residual_rule["min_stratum_n"])

    stratum_status: list[tuple[str, int]] = []  # (stratum_key, sign in {-1, 0, +1})
    for key, rep_entries in ordered_strata_replicate_biases:
        pos_count = sum(1 for bias, n in rep_entries if n >= min_n and bias > bias_thr)
        neg_count = sum(1 for bias, n in rep_entries if n >= min_n and bias < -bias_thr)
        if pos_count >= min_rep:
            stratum_status.append((key, 1))
        elif neg_count >= min_rep:
            stratum_status.append((key, -1))
        else:
            stratum_status.append((key, 0))

    flagged_pairs: list[tuple[str, str, str]] = []
    for idx in range(len(stratum_status) - 1):
        k1, s1 = stratum_status[idx]
        k2, s2 = stratum_status[idx + 1]
        if s1 != 0 and s1 == s2:
            direction = "POSITIVE_BIAS" if s1 > 0 else "NEGATIVE_BIAS"
            flagged_pairs.append((k1, k2, direction))

    return {
        "flagged": bool(flagged_pairs),
        "adjacent_biased_strata": [
            {"first_stratum": a, "second_stratum": b, "direction": d} for a, b, d in flagged_pairs
        ],
    }


def model_b_gate(
    per_run_blocks_a: Sequence[RunBlocks],
    per_run_blocks_b: Sequence[RunBlocks] | None = None,
    *,
    values_a_by_run: Mapping[str, Sequence[float]],
    values_b_by_run: Mapping[str, Sequence[float]],
    policy: UncertaintyPolicy | None = None,
    seed: int | None = None,
) -> dict[str, Any]:
    """Paired cluster-resampled Model B escalation gate on SELECTION runs (§5.8, D10)."""
    pol = policy or UncertaintyPolicy.default()
    eff_seed = (
        seed if seed is not None else derive_bootstrap_seed(pol.base_seed, "MODEL_B_SELECTION_GATE")
    )
    sorted_runs_a = _validate_run_blocks_collection(per_run_blocks_a)
    if per_run_blocks_b is not None:
        sorted_runs_b = _validate_run_blocks_collection(per_run_blocks_b)
        if [(r.run_id, r.cell_key, r.blocks) for r in sorted_runs_a] != [
            (r.run_id, r.cell_key, r.blocks) for r in sorted_runs_b
        ]:
            raise ValueError(
                "Model A and Model B selection runs must have identical run_id, cell_key, and blocks"
            )

    for rb in sorted_runs_a:
        if rb.run_id not in values_a_by_run or rb.run_id not in values_b_by_run:
            raise ValueError(f"Missing CRPS values for run_id={rb.run_id!r}")
        n_idx = sum(len(b) for b in rb.blocks)
        if len(values_a_by_run[rb.run_id]) != n_idx or len(values_b_by_run[rb.run_id]) != n_idx:
            raise ValueError(f"CRPS length mismatch for run_id={rb.run_id!r}")
        for x in values_a_by_run[rb.run_id]:
            _require_strict_float(x, f"values_a_by_run[{rb.run_id}]")
        for x in values_b_by_run[rb.run_id]:
            _require_strict_float(x, f"values_b_by_run[{rb.run_id}]")

    mean_a_fn = _make_equal_run_mean_callable(values_a_by_run)
    mean_b_fn = _make_equal_run_mean_callable(values_b_by_run)

    def relative_reduction_fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        ma = mean_a_fn(draws)
        mb = mean_b_fn(draws)
        if ma is None or mb is None or ma <= 0.0:
            return None
        return 1.0 - (mb / ma)

    k = len(sorted_runs_a)
    min_k = int(pol.model_b["min_selection_clusters"])
    min_pt = float(pol.model_b["min_point_reduction"])
    min_lb = float(pol.model_b["min_lower_bound"])

    boot = paired_bootstrap(
        sorted_runs_a,
        {
            "relative_crps_reduction": relative_reduction_fn,
            "mean_crps_model_a": mean_a_fn,
            "mean_crps_model_b": mean_b_fn,
        },
        policy=pol,
        seed=eff_seed,
        block_size=pol.primary_block_size,
    )
    red_summary = boot["relative_crps_reduction"]
    base_summary = boot["mean_crps_model_a"]
    cand_summary = boot["mean_crps_model_b"]

    reasons: list[str] = list(red_summary.flags)
    if k < min_k:
        if "INSUFFICIENT_CLUSTERS" not in reasons:
            reasons.append("INSUFFICIENT_CLUSTERS")
        decision = "INCONCLUSIVE"
        escalate = False
    elif (
        base_summary.point is None
        or base_summary.point <= 0.0
        or base_summary.lower is None
        or base_summary.lower <= 0.0
    ):
        reasons.append("NONPOSITIVE_BASELINE_CRPS")
        decision = "INCONCLUSIVE"
        escalate = False
    elif any(f in ("LOW_USABLE_RESAMPLES", "INSUFFICIENT_CLUSTERS") for f in reasons) or (
        red_summary.point is None or red_summary.lower is None or red_summary.upper is None
    ):
        decision = "INCONCLUSIVE"
        escalate = False
    elif red_summary.point >= min_pt and red_summary.lower > min_lb:
        if red_summary.degenerate:
            decision = "INCONCLUSIVE"
            escalate = False
        else:
            reasons.append("POINT_AND_LOWER_BOUND_EXCEED_THRESHOLD")
            decision = "ESCALATION_SUPPORTED"
            escalate = True
    elif red_summary.point < min_pt or red_summary.upper <= min_lb:
        reasons.append("BELOW_ESCALATION_THRESHOLD")
        decision = "NOT_SUPPORTED"
        escalate = False
    else:
        reasons.append("STRADDLES_ESCALATION_BOUND")
        decision = "INCONCLUSIVE"
        escalate = False

    return {
        "metric": str(pol.model_b["metric"]),
        "decision": decision,
        "escalate_to_model_b": escalate,
        "point_relative_crps_reduction": red_summary.point,
        "interval": red_summary.to_dict(),
        "baseline_mean_crps_interval": base_summary.to_dict(),
        "candidate_mean_crps_interval": cand_summary.to_dict(),
        "n_clusters": red_summary.n_clusters,
        "n_usable": red_summary.n_usable,
        "flags": list(dict.fromkeys(reasons)),
    }


def _make_equal_run_mean_callable(
    values_by_run: Mapping[str, Sequence[float]],
) -> Callable[[Sequence[tuple[str, tuple[int, ...]]]], float | None]:
    def _fn(draws: Sequence[tuple[str, tuple[int, ...]]]) -> float | None:
        if not draws:
            return None
        means: list[float] = []
        for run_id, idxs in draws:
            if not idxs:
                return None
            arr = values_by_run[run_id]
            means.append(sum(float(arr[i]) for i in idxs) / len(idxs))
        return sum(means) / len(means)

    return _fn
