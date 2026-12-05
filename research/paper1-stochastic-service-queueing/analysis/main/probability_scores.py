from __future__ import annotations

import bisect
import dataclasses
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

CRPS_POLICY_SCHEMA_VERSION = "paper1-crps-policy-v1"
CRPS_IMPLEMENTATION_VERSION = "paper1-crps-scorer-v2"
# b4 record amendment A1.2 (signed 2026-12-05): the round-off term became 256 * ulp, so the b4 id
# became "-r1"; the pre-A1 id is retired and refused (no manifest with it was ever frozen).
CRPS_IMPLEMENTATION_VERSION_B4 = "paper1-crps-scorer-v3-b4-r1"
CRPS_IMPLEMENTATIONS: tuple[str, ...] = (CRPS_IMPLEMENTATION_VERSION, CRPS_IMPLEMENTATION_VERSION_B4)
CRPS_IMPLEMENTATIONS_RETIRED: Mapping[str, str] = {
    "paper1-crps-scorer-v3-b4": (
        "retired by b4 record amendment A1 (signed 2026-12-05): its error estimate used the 16-ulp "
        "round-off term; use 'paper1-crps-scorer-v3-b4-r1'"
    ),
}
# Per-row routine id (b4 record section 3; binding across plans).
CRPS_ROUTINE_CURRENT = "current"
CRPS_ROUTINE_B4 = "b4"
CRPS_ROUTINE_FALLBACK = "current_after_b4_fallback"
# Routine-count label of ORACLE-mode rows (closed form at the realised N; amendment A1.2).
CRPS_ROUTINE_ORACLE = "oracle_closed_form"
# Round-off multiplier of the b4 error budget (amendment A1.2; empirical constant, A1.3).
B4_ROUNDOFF_ULPS = 256.0


def unknown_crps_implementation_message(implementation: object) -> str:
    """Error text for an implementation id outside CRPS_IMPLEMENTATIONS; names a retired id's reason."""
    msg = f"unknown CRPS implementation {implementation!r}"
    reason = CRPS_IMPLEMENTATIONS_RETIRED.get(implementation) if isinstance(implementation, str) else None
    return f"{msg} ({reason})" if reason else msg

SUPPORTED_DISTRIBUTION_KINDS: tuple[str, ...] = (
    "point",
    "empirical",
    "lognormal",
    "gamma",
    "weibull",
)

_SQRT2 = math.sqrt(2.0)
_LOG_SQRT_PI = 0.5 * math.log(math.pi)
_MAX_EXP_ARG = 709.0


class CrpsNumericalError(RuntimeError):
    """Raised when CRPS special functions or numerical quadrature cannot meet accuracy guarantees."""


class UnsupportedTailContractError(ValueError):
    """Raised when a distribution or CDF callback lacks a supported positive-support tail contract."""


def _require_finite_float(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        msg = f"{name} must be a finite real number, got {value!r}"
        raise ValueError(msg)  # noqa: TRY004
    fval = float(value)
    if not math.isfinite(fval):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return 0.0 if fval == 0.0 else fval


def _require_positive_int(value: object, name: str, *, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        msg = f"{name} must be an integer, got {value!r}"
        raise ValueError(msg)  # noqa: TRY004
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}, got {value}")
    return value


@dataclass(frozen=True, slots=True)
class DistributionSpec:
    """Canonical positive-support distribution specification for T8 CRPS scoring."""

    kind: str
    parameters: tuple[float, ...] = ()
    support: tuple[float, ...] = ()
    probabilities: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.kind, str) or self.kind not in SUPPORTED_DISTRIBUTION_KINDS:
            raise UnsupportedTailContractError(f"unsupported distribution kind: {self.kind!r}")

        params = tuple(_require_finite_float(v, "parameter") for v in self.parameters)
        supp = tuple(_require_finite_float(v, "support") for v in self.support)
        probs = tuple(_require_finite_float(v, "probability") for v in self.probabilities)

        if self.kind == "point":
            if len(params) != 1 or supp or probs:
                raise ValueError("point distribution requires parameters=(location,) and empty support/probabilities")
            if params[0] < 0.0:
                raise ValueError(f"point distribution location must be >= 0, got {params[0]}")
            object.__setattr__(self, "parameters", params)
            object.__setattr__(self, "support", ())
            object.__setattr__(self, "probabilities", ())
            return

        if self.kind == "empirical":
            if params:
                raise ValueError("empirical distribution must have empty parameters")
            if not supp or len(supp) != len(probs):
                raise ValueError("empirical distribution requires non-empty support and matching probabilities")
            for x_val in supp:
                if x_val < 0.0:
                    raise ValueError(f"empirical support must be non-negative, got {x_val}")
            for p_val in probs:
                if p_val < 0.0:
                    raise ValueError(f"empirical probability mass must be non-negative, got {p_val}")
            total_p = math.fsum(probs)
            if not math.isfinite(total_p) or abs(total_p - 1.0) > 1e-12:
                raise ValueError(f"empirical probabilities must sum to 1 within 1e-12, got {total_p:.16g}")

            merged: dict[float, float] = {}
            for x_val, p_val in zip(supp, probs, strict=True):
                if p_val > 0.0:
                    merged[x_val] = merged.get(x_val, 0.0) + p_val
            if not merged:
                raise ValueError("empirical distribution must have at least one positive probability mass")

            sorted_items = sorted(merged.items(), key=lambda item: item[0])
            norm_total = math.fsum(p_val for _, p_val in sorted_items)
            norm_support = tuple(x_val for x_val, _ in sorted_items)
            norm_probs = tuple(p_val / norm_total for _, p_val in sorted_items)
            object.__setattr__(self, "parameters", ())
            object.__setattr__(self, "support", norm_support)
            object.__setattr__(self, "probabilities", norm_probs)
            return

        if self.kind == "lognormal":
            if len(params) != 2 or supp or probs:
                raise ValueError("lognormal distribution requires parameters=(mu, sigma) and empty support")
            _, sigma = params
            if sigma < 0.0:
                raise ValueError(f"lognormal sigma must be >= 0, got {sigma}")
            object.__setattr__(self, "parameters", params)
            object.__setattr__(self, "support", ())
            object.__setattr__(self, "probabilities", ())
            return

        if self.kind in ("gamma", "weibull"):
            if len(params) != 2 or supp or probs:
                raise ValueError(f"{self.kind} distribution requires parameters=(shape, scale) and empty support")
            shape, scale = params
            if shape <= 0.0 or scale <= 0.0:
                raise ValueError(f"{self.kind} shape and scale must be > 0, got {(shape, scale)}")
            object.__setattr__(self, "parameters", params)
            object.__setattr__(self, "support", ())
            object.__setattr__(self, "probabilities", ())
            return


@dataclass(frozen=True, slots=True)
class CrpsPolicy:
    """Frozen numerical accuracy and work budget policy for T8 CRPS computation."""

    schema_version: str = CRPS_POLICY_SCHEMA_VERSION
    abs_tol_s: float = 1e-8
    rel_tol: float = 1e-7
    max_evaluations: int = 131072
    max_depth: int = 30
    max_tail_doublings: int = 80
    selection_abs_cap_s: float = 1e-8

    def __post_init__(self) -> None:
        if not isinstance(self.schema_version, str) or self.schema_version != CRPS_POLICY_SCHEMA_VERSION:
            raise ValueError(f"unsupported CrpsPolicy schema_version: {self.schema_version!r}")
        abs_tol = _require_finite_float(self.abs_tol_s, "abs_tol_s")
        rel_tol = _require_finite_float(self.rel_tol, "rel_tol")
        sel_cap = _require_finite_float(self.selection_abs_cap_s, "selection_abs_cap_s")
        if abs_tol <= 0.0:
            raise ValueError(f"abs_tol_s must be > 0, got {abs_tol}")
        if rel_tol < 0.0:
            raise ValueError(f"rel_tol must be >= 0, got {rel_tol}")
        if sel_cap <= 0.0:
            raise ValueError(f"selection_abs_cap_s must be > 0, got {sel_cap}")
        max_evals = _require_positive_int(self.max_evaluations, "max_evaluations", minimum=16)
        max_depth = _require_positive_int(self.max_depth, "max_depth", minimum=1)
        max_doublings = _require_positive_int(self.max_tail_doublings, "max_tail_doublings", minimum=1)

        object.__setattr__(self, "abs_tol_s", abs_tol)
        object.__setattr__(self, "rel_tol", rel_tol)
        object.__setattr__(self, "selection_abs_cap_s", sel_cap)
        object.__setattr__(self, "max_evaluations", max_evals)
        object.__setattr__(self, "max_depth", max_depth)
        object.__setattr__(self, "max_tail_doublings", max_doublings)

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "abs_tol_s": self.abs_tol_s,
            "rel_tol": self.rel_tol,
            "max_evaluations": self.max_evaluations,
            "max_depth": self.max_depth,
            "max_tail_doublings": self.max_tail_doublings,
            "selection_abs_cap_s": self.selection_abs_cap_s,
        }

    @classmethod
    def from_payload(cls, payload: Mapping[str, object]) -> CrpsPolicy:
        if not isinstance(payload, Mapping):
            msg = "CrpsPolicy payload must be a mapping"
            raise ValueError(msg)  # noqa: TRY004
        expected_keys = {
            "schema_version",
            "abs_tol_s",
            "rel_tol",
            "max_evaluations",
            "max_depth",
            "max_tail_doublings",
            "selection_abs_cap_s",
        }
        if set(payload.keys()) != expected_keys:
            raise ValueError(f"CrpsPolicy payload keys mismatch: {sorted(payload.keys())}")
        return cls(
            schema_version=str(payload["schema_version"]),
            abs_tol_s=_require_finite_float(payload["abs_tol_s"], "abs_tol_s"),
            rel_tol=_require_finite_float(payload["rel_tol"], "rel_tol"),
            max_evaluations=_require_positive_int(payload["max_evaluations"], "max_evaluations", minimum=16),
            max_depth=_require_positive_int(payload["max_depth"], "max_depth", minimum=1),
            max_tail_doublings=_require_positive_int(payload["max_tail_doublings"], "max_tail_doublings", minimum=1),
            selection_abs_cap_s=_require_finite_float(payload["selection_abs_cap_s"], "selection_abs_cap_s"),
        )


_DEFAULT_CRPS_POLICY = CrpsPolicy()


@dataclass(frozen=True, slots=True)
class CrpsResult:
    """Result of a CRPS calculation with numerical diagnostics and error/tail accounting."""

    value_s: float
    method: str
    error_estimate_s: float
    tail_bound_s: float
    upper_s: float | None
    evaluations: int
    converged: bool
    policy_version: str = CRPS_POLICY_SCHEMA_VERSION
    routine_id: str = CRPS_ROUTINE_CURRENT


def normal_cdf(z: float) -> float:
    """Standard normal CDF Phi(z) via erfc without left-tail subtraction cancellation."""
    z_val = _require_finite_float(z, "z")
    return 0.5 * math.erfc(-z_val / _SQRT2)


def normal_sf(z: float) -> float:
    """Standard normal survival function 1 - Phi(z) = Phi(-z) via erfc."""
    z_val = _require_finite_float(z, "z")
    return 0.5 * math.erfc(z_val / _SQRT2)


def regularized_gamma_pq(
    a: float,
    x: float,
    *,
    max_iter: int = 2000,
    eps: float = 1e-15,
) -> tuple[float, float]:
    """Compute regularized lower P(a, x) and upper Q(a, x) incomplete gamma without silent exhaustion."""
    a_val = _require_finite_float(a, "a")
    x_val = _require_finite_float(x, "x")
    max_it = _require_positive_int(max_iter, "max_iter", minimum=1)
    eps_val = _require_finite_float(eps, "eps")
    if a_val <= 0.0 or x_val < 0.0 or eps_val <= 0.0:
        raise CrpsNumericalError(f"invalid regularized_gamma_pq arguments: a={a_val}, x={x_val}, eps={eps_val}")

    if x_val == 0.0:
        return (0.0, 1.0)

    log_pref = -x_val + a_val * math.log(x_val) - math.lgamma(a_val)
    if not math.isfinite(log_pref):
        raise CrpsNumericalError(f"non-finite gamma log prefactor for a={a_val}, x={x_val}")

    if x_val < a_val + 1.0:
        ap = a_val
        term = 1.0 / a_val
        sum_val = term
        converged = False
        for _ in range(1, max_it + 1):
            ap += 1.0
            term *= x_val / ap
            sum_val += term
            if not math.isfinite(sum_val):
                raise CrpsNumericalError(f"series overflow in regularized_gamma_pq for a={a_val}, x={x_val}")
            if abs(term) <= abs(sum_val) * eps_val:
                converged = True
                break
        if not converged:
            raise CrpsNumericalError(
                f"regularized_gamma_pq series failed to converge in {max_it} iterations for a={a_val}, x={x_val}"
            )
        if log_pref < -745.0:
            return (0.0, 1.0)
        p_val = sum_val * math.exp(log_pref)
        if not math.isfinite(p_val):
            raise CrpsNumericalError(f"non-finite P(a, x) for a={a_val}, x={x_val}")
        p_clamped = min(1.0, max(0.0, p_val))
        return (p_clamped, 1.0 - p_clamped)

    b = x_val + 1.0 - a_val
    c = 1.0 / 1e-30
    d = 1.0 / b if abs(b) >= 1e-30 else 1.0 / 1e-30
    h = d
    converged = False
    for idx in range(1, max_it + 1):
        an = -idx * (idx - a_val)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-30:
            d = 1e-30
        c = b + an / c
        if abs(c) < 1e-30:
            c = 1e-30
        d = 1.0 / d
        delta = d * c
        h *= delta
        if not math.isfinite(h):
            raise CrpsNumericalError(f"continued-fraction overflow in regularized_gamma_pq for a={a_val}, x={x_val}")
        if abs(delta - 1.0) <= eps_val:
            converged = True
            break
    if not converged:
        raise CrpsNumericalError(
            f"regularized_gamma_pq continued fraction failed to converge in {max_it} iterations for a={a_val}, x={x_val}"
        )
    if log_pref < -745.0:
        return (1.0, 0.0)
    q_val = h * math.exp(log_pref)
    if not math.isfinite(q_val):
        raise CrpsNumericalError(f"non-finite Q(a, x) for a={a_val}, x={x_val}")
    q_clamped = min(1.0, max(0.0, q_val))
    return (1.0 - q_clamped, q_clamped)


def distribution_cdf(distribution: DistributionSpec, s: float, *, left_limit: bool = False) -> float:
    """Evaluate F(s) (or left-limit F(s-) for discrete jumps) for a supported positive-support law."""
    s_val = _require_finite_float(s, "s")
    if s_val < 0.0:
        return 0.0

    kind = distribution.kind
    if kind == "point":
        loc = distribution.parameters[0]
        if left_limit:
            return 1.0 if s_val > loc else 0.0
        return 1.0 if s_val >= loc else 0.0

    if kind == "empirical":
        total = 0.0
        for x_val, p_val in zip(distribution.support, distribution.probabilities, strict=True):
            if (x_val < s_val) if left_limit else (x_val <= s_val):
                total += p_val
            else:
                break
        return min(1.0, max(0.0, total))

    if s_val == 0.0:
        if kind == "lognormal":
            mu, sigma = distribution.parameters
            if sigma == 0.0:
                loc = math.exp(mu)
                return (1.0 if 0.0 > loc else 0.0) if left_limit else (1.0 if 0.0 >= loc else 0.0)
        return 0.0

    if kind == "lognormal":
        mu, sigma = distribution.parameters
        if sigma == 0.0:
            if mu > _MAX_EXP_ARG:
                raise CrpsNumericalError(f"lognormal point location overflow: mu={mu}")
            loc = math.exp(mu)
            return (1.0 if s_val > loc else 0.0) if left_limit else (1.0 if s_val >= loc else 0.0)
        z = (math.log(s_val) - mu) / sigma
        return normal_cdf(z)

    if kind == "gamma":
        shape_k, scale_theta = distribution.parameters
        p_val, _ = regularized_gamma_pq(shape_k, s_val / scale_theta)
        return p_val

    if kind == "weibull":
        shape_k, scale_lambda = distribution.parameters
        ratio = s_val / scale_lambda
        log_z = shape_k * math.log(ratio)
        if log_z > _MAX_EXP_ARG:
            return 1.0
        z = math.exp(log_z)
        return -math.expm1(-z)

    raise UnsupportedTailContractError(f"unsupported distribution kind: {kind!r}")


def distribution_sf(distribution: DistributionSpec, s: float, *, left_limit: bool = False) -> float:
    """Evaluate survival function 1 - F(s) directly in the upper tail without 1 - P cancellation."""
    s_val = _require_finite_float(s, "s")
    if s_val < 0.0:
        return 1.0

    kind = distribution.kind
    if kind in ("point", "empirical"):
        return 1.0 - distribution_cdf(distribution, s_val, left_limit=left_limit)

    if s_val == 0.0:
        return 1.0 - distribution_cdf(distribution, 0.0, left_limit=left_limit)

    if kind == "lognormal":
        mu, sigma = distribution.parameters
        if sigma == 0.0:
            return 1.0 - distribution_cdf(distribution, s_val, left_limit=left_limit)
        z = (math.log(s_val) - mu) / sigma
        return normal_sf(z)

    if kind == "gamma":
        shape_k, scale_theta = distribution.parameters
        _, q_val = regularized_gamma_pq(shape_k, s_val / scale_theta)
        return q_val

    if kind == "weibull":
        shape_k, scale_lambda = distribution.parameters
        log_z = shape_k * math.log(s_val / scale_lambda)
        if log_z > _MAX_EXP_ARG:
            return 0.0
        z = math.exp(log_z)
        return math.exp(-z)

    raise UnsupportedTailContractError(f"unsupported distribution kind: {kind!r}")


def distribution_tail_first_moment(distribution: DistributionSpec, upper_s: float) -> float:
    """Compute E[X * 1{X > U}] for U >= 0 using direct upper-tail special functions (§4.3)."""
    u_val = _require_finite_float(upper_s, "upper_s")
    if u_val < 0.0:
        raise ValueError(f"upper_s must be >= 0, got {u_val}")

    kind = distribution.kind
    if kind == "point":
        loc = distribution.parameters[0]
        return loc if loc > u_val else 0.0

    if kind == "empirical":
        return math.fsum(
            p_val * x_val
            for x_val, p_val in zip(distribution.support, distribution.probabilities, strict=True)
            if x_val > u_val
        )

    if kind == "lognormal":
        mu, sigma = distribution.parameters
        mean_log = mu + 0.5 * sigma * sigma
        if mean_log > _MAX_EXP_ARG:
            raise CrpsNumericalError(f"lognormal first moment overflow: mu={mu}, sigma={sigma}")
        mean_val = math.exp(mean_log)
        if sigma == 0.0:
            return mean_val if mean_val > u_val else 0.0
        if u_val <= 0.0:
            return mean_val
        arg = (mu + sigma * sigma - math.log(u_val)) / sigma
        return mean_val * normal_cdf(arg)

    if kind == "gamma":
        shape_k, scale_theta = distribution.parameters
        mean_val = shape_k * scale_theta
        if not math.isfinite(mean_val):
            raise CrpsNumericalError(f"gamma first moment overflow: k={shape_k}, theta={scale_theta}")
        if u_val <= 0.0:
            return mean_val
        _, q_val = regularized_gamma_pq(shape_k + 1.0, u_val / scale_theta)
        return mean_val * q_val

    if kind == "weibull":
        shape_k, scale_lambda = distribution.parameters
        inv_k = 1.0 / shape_k
        log_gamma = math.lgamma(1.0 + inv_k)
        log_mean = math.log(scale_lambda) + log_gamma
        if log_mean > _MAX_EXP_ARG:
            raise CrpsNumericalError(f"weibull first moment overflow: k={shape_k}, lambda={scale_lambda}")
        mean_val = math.exp(log_mean)
        if u_val <= 0.0:
            return mean_val
        log_z = shape_k * math.log(u_val / scale_lambda)
        if log_z > _MAX_EXP_ARG:
            return 0.0
        z = math.exp(log_z)
        _, q_val = regularized_gamma_pq(1.0 + inv_k, z)
        return mean_val * q_val

    raise UnsupportedTailContractError(f"unsupported distribution kind: {kind!r}")


def _finalize_closed_form_value(raw_value: float, scale_ref: float, method: str, policy: CrpsPolicy) -> CrpsResult:
    if not math.isfinite(raw_value):
        raise CrpsNumericalError(f"non-finite closed-form CRPS result ({method}): {raw_value}")
    roundoff_est = max(16.0 * math.ulp(max(abs(raw_value), scale_ref, 1.0)), 1e-16)
    target_tol = policy.abs_tol_s + policy.rel_tol * abs(raw_value)
    if roundoff_est > target_tol:
        raise CrpsNumericalError(
            f"floating-point roundoff estimate {roundoff_est:.3e} exceeds policy tolerance {target_tol:.3e}"
        )
    if raw_value < 0.0:
        if abs(raw_value) <= min(roundoff_est * 4.0, policy.abs_tol_s):
            raw_value = 0.0
        else:
            raise CrpsNumericalError(f"negative closed-form CRPS beyond roundoff tolerance ({method}): {raw_value}")
    return CrpsResult(
        value_s=float(raw_value),
        method=method,
        error_estimate_s=float(roundoff_est),
        tail_bound_s=0.0,
        upper_s=None,
        evaluations=1,
        converged=True,
        policy_version=policy.schema_version,
    )


def _crps_empirical_sorted(
    support: tuple[float, ...],
    probabilities: tuple[float, ...],
    y_obs: float,
    policy: CrpsPolicy,
) -> CrpsResult:
    """Compute exact finite-support CRPS in O(n) on canonical sorted support via prefix sums."""
    first_term = math.fsum(
        p_val * abs(x_val - y_obs) for x_val, p_val in zip(support, probabilities, strict=True)
    )
    prefix_prob = 0.0
    prefix_first_moment = 0.0
    half_spread_terms: list[float] = []
    for x_val, p_val in zip(support, probabilities, strict=True):
        half_spread_terms.append(p_val * (x_val * prefix_prob - prefix_first_moment))
        prefix_prob += p_val
        prefix_first_moment += p_val * x_val
    half_spread = math.fsum(half_spread_terms)
    raw_value = first_term - half_spread
    scale_ref = max(support[-1], y_obs, first_term, half_spread, 1.0)
    res = _finalize_closed_form_value(raw_value, scale_ref, "exact_finite_support", policy)
    return CrpsResult(
        value_s=res.value_s,
        method=res.method,
        error_estimate_s=res.error_estimate_s,
        tail_bound_s=0.0,
        upper_s=max(support[-1], y_obs),
        evaluations=len(support),
        converged=True,
        policy_version=policy.schema_version,
    )


def crps_distribution(
    distribution: DistributionSpec,
    y_obs: float,
    *,
    policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
) -> CrpsResult:
    """Compute closed-form or exact finite-support CRPS for a single DistributionSpec (§4.2)."""
    if not isinstance(distribution, DistributionSpec):
        raise TypeError(f"distribution must be a DistributionSpec, got {type(distribution)!r}")
    if not isinstance(policy, CrpsPolicy):
        raise TypeError(f"policy must be a CrpsPolicy, got {type(policy)!r}")
    try:
        y_val = _require_finite_float(y_obs, "y_obs")
    except ValueError as exc:
        raise CrpsNumericalError(str(exc)) from exc
    if y_val < 0.0:
        raise CrpsNumericalError(f"y_obs must be >= 0 for positive-support laws, got {y_val}")

    kind = distribution.kind
    if kind == "point":
        loc = distribution.parameters[0]
        raw = abs(loc - y_val)
        return _finalize_closed_form_value(raw, max(loc, y_val), "closed_form_point", policy)

    if kind == "empirical":
        return _crps_empirical_sorted(distribution.support, distribution.probabilities, y_val, policy)

    if kind == "lognormal":
        mu, sigma = distribution.parameters
        mean_log = mu + 0.5 * sigma * sigma
        if mean_log > _MAX_EXP_ARG:
            raise CrpsNumericalError(f"lognormal mean overflow: mu={mu}, sigma={sigma}")
        mean_val = math.exp(mean_log)
        if sigma == 0.0:
            raw = abs(mean_val - y_val)
            return _finalize_closed_form_value(raw, max(mean_val, y_val), "closed_form_lognormal_point_limit", policy)
        if y_val == 0.0:
            raw = mean_val * math.erfc(sigma / 2.0)
            return _finalize_closed_form_value(raw, mean_val, "closed_form_lognormal", policy)
        z = (math.log(y_val) - mu) / sigma
        term1 = y_val * math.erf(z / _SQRT2)
        term2 = 2.0 * mean_val * (normal_sf(z - sigma) - normal_cdf(sigma / _SQRT2))
        raw = term1 + term2
        return _finalize_closed_form_value(raw, max(mean_val, y_val), "closed_form_lognormal", policy)

    if kind == "gamma":
        shape_k, scale_theta = distribution.parameters
        mean_val = shape_k * scale_theta
        if not math.isfinite(mean_val):
            raise CrpsNumericalError(f"gamma mean overflow: k={shape_k}, theta={scale_theta}")
        x_scaled = y_val / scale_theta
        p_k, q_k = regularized_gamma_pq(shape_k, x_scaled)
        p_k1, q_k1 = regularized_gamma_pq(shape_k + 1.0, x_scaled)
        log_ratio = math.lgamma(shape_k + 0.5) - math.lgamma(shape_k) - _LOG_SQRT_PI
        if log_ratio > _MAX_EXP_ARG:
            raise CrpsNumericalError(f"gamma beta ratio overflow for k={shape_k}")
        spread_half = scale_theta * math.exp(log_ratio)
        raw = y_val * (p_k - q_k) - mean_val * (p_k1 - q_k1) - spread_half
        return _finalize_closed_form_value(raw, max(mean_val, y_val, spread_half), "closed_form_gamma", policy)

    if kind == "weibull":
        shape_k, scale_lambda = distribution.parameters
        inv_k = 1.0 / shape_k
        log_mean = math.log(scale_lambda) + math.lgamma(1.0 + inv_k)
        if log_mean > _MAX_EXP_ARG:
            raise CrpsNumericalError(f"weibull mean overflow: k={shape_k}, lambda={scale_lambda}")
        mean_val = math.exp(log_mean)
        if y_val == 0.0:
            z = 0.0
            p_inc = 0.0
            cdf_term = -1.0
        else:
            log_z = shape_k * math.log(y_val / scale_lambda)
            if log_z > _MAX_EXP_ARG:
                z = math.inf
                p_inc = 1.0
                cdf_term = 1.0
            else:
                z = math.exp(log_z)
                p_inc, _ = regularized_gamma_pq(1.0 + inv_k, z)
                cdf_term = -2.0 * math.expm1(-z) - 1.0
        raw = y_val * cdf_term - 2.0 * mean_val * p_inc + mean_val * (2.0 ** (-inv_k))
        return _finalize_closed_form_value(raw, max(mean_val, y_val), "closed_form_weibull", policy)

    raise UnsupportedTailContractError(f"unsupported distribution kind: {kind!r}")


def _component_landmarks(dist: DistributionSpec) -> list[float]:
    kind = dist.kind
    if kind == "point":
        return [dist.parameters[0]]
    if kind == "empirical":
        return list(dist.support)
    if kind == "lognormal":
        mu, sigma = dist.parameters
        if sigma == 0.0:
            return [math.exp(min(mu, _MAX_EXP_ARG))]
        med = math.exp(min(mu, _MAX_EXP_ARG))
        mode = math.exp(min(mu - sigma * sigma, _MAX_EXP_ARG))
        mean_val = math.exp(min(mu + 0.5 * sigma * sigma, _MAX_EXP_ARG))
        pts = [mode, med, mean_val, med * 1e-4]
        for k_step in (-4, -2, -1, 1, 2, 3, 4):
            pts.append(math.exp(min(mu + k_step * sigma, _MAX_EXP_ARG)))
        return pts
    if kind == "gamma":
        shape_k, scale_theta = dist.parameters
        mean_val = shape_k * scale_theta
        std_val = math.sqrt(shape_k) * scale_theta
        mode = max(0.0, (shape_k - 1.0) * scale_theta)
        pts = [mean_val * 1e-4, scale_theta * 0.1, mode, mean_val]
        for mult in (0.25, 0.5, 2.0, 4.0, 8.0):
            pts.append(mean_val + mult * std_val)
        return pts
    if kind == "weibull":
        shape_k, scale_lambda = dist.parameters
        inv_k = 1.0 / shape_k
        med = scale_lambda * (math.log(2.0) ** inv_k)
        pts = [scale_lambda * 1e-4, med * 0.1, med, scale_lambda]
        for q_p in (0.01, 0.1, 0.25, 0.75, 0.9, 0.99, 0.999):
            pts.append(scale_lambda * ((-math.log(1.0 - q_p)) ** inv_k))
        return pts
    return []


def _merge_sorted_landmarks(raw_points: Sequence[float], upper_s: float) -> list[float]:
    filtered = [0.0, upper_s]
    for pt in raw_points:
        if math.isfinite(pt) and 0.0 < pt < upper_s:
            filtered.append(float(pt))
    filtered.sort()
    merged: list[float] = [filtered[0]]
    for pt in filtered[1:]:
        prev = merged[-1]
        min_gap = 1e-13 * max(1.0, abs(pt), abs(prev))
        if pt - prev > min_gap:
            merged.append(pt)
    if merged[-1] != upper_s:
        if upper_s - merged[-1] <= 1e-13 * max(1.0, upper_s) and len(merged) > 1:
            merged[-1] = upper_s
        else:
            merged.append(upper_s)
    return merged


def _adaptive_simpson_panels(
    eval_panel_fn: Callable[[ float, float, float], float],
    landmarks: Sequence[float],
    *,
    interior_tol_s: float,
    max_evaluations: int,
    max_depth: int,
    initial_evaluations: int = 0,
) -> tuple[float, float, int]:
    """Integrate smooth panels [a, b] via recursive adaptive Simpson with strict work/depth budgets."""
    total_span = landmarks[-1] - landmarks[0]
    if total_span <= 0.0:
        return (0.0, 0.0, initial_evaluations)

    eval_count = initial_evaluations
    total_integral = 0.0
    total_error_est = 0.0

    def _eval(s_pt: float, a_panel: float, b_panel: float) -> float:
        nonlocal eval_count
        eval_count += 1
        if eval_count > max_evaluations:
            raise CrpsNumericalError(
                f"CRPS quadrature exceeded max_evaluations={max_evaluations}"
            )
        val = eval_panel_fn(s_pt, a_panel, b_panel)
        if not math.isfinite(val):
            raise CrpsNumericalError(f"non-finite CRPS integrand {val} at s={s_pt}")
        return val

    for idx in range(len(landmarks) - 1):
        a_panel = landmarks[idx]
        b_panel = landmarks[idx + 1]
        h_panel = b_panel - a_panel
        if h_panel <= 0.0:
            continue
        panel_tol = max(interior_tol_s * (h_panel / total_span), interior_tol_s / max(64, len(landmarks) * 4))
        m_panel = 0.5 * (a_panel + b_panel)
        fa = _eval(a_panel, a_panel, b_panel)
        fm = _eval(m_panel, a_panel, b_panel)
        fb = _eval(b_panel, a_panel, b_panel)
        s_whole = (h_panel / 6.0) * (fa + 4.0 * fm + fb)

        stack: list[tuple[float, float, float, float, float, float, float, int]] = [
            (a_panel, b_panel, fa, fm, fb, s_whole, panel_tol, 0)
        ]
        panel_sum = 0.0
        panel_err = 0.0
        while stack:
            a, b, f_a, f_m, f_b, s_ab, tol, depth = stack.pop()
            mid = 0.5 * (a + b)
            left_m = 0.5 * (a + mid)
            right_m = 0.5 * (mid + b)
            if left_m <= a or mid <= left_m or right_m <= mid or b <= right_m:
                raise CrpsNumericalError(
                    f"floating-point resolution exhausted on interval [{a}, {b}] before meeting tolerance {tol}"
                )
            f_lm = _eval(left_m, a_panel, b_panel)
            f_rm = _eval(right_m, a_panel, b_panel)
            h_sub = mid - a
            s_left = (h_sub / 6.0) * (f_a + 4.0 * f_lm + f_m)
            s_right = (h_sub / 6.0) * (f_m + 4.0 * f_rm + f_b)
            s_fine = s_left + s_right
            err = abs(s_fine - s_ab) / 15.0
            if err <= tol:
                panel_sum += s_fine + (s_fine - s_ab) / 15.0
                panel_err += err
                continue
            if depth >= max_depth:
                raise CrpsNumericalError(
                    f"CRPS adaptive Simpson exceeded max_depth={max_depth} on [{a}, {b}] (err={err:.3e} > tol={tol:.3e})"
                )
            stack.append((mid, b, f_m, f_rm, f_b, s_right, 0.5 * tol, depth + 1))
            stack.append((a, mid, f_a, f_lm, f_m, s_left, 0.5 * tol, depth + 1))

        total_integral += panel_sum
        total_error_est += panel_err

    return (total_integral, total_error_est, eval_count)


def _mixture_active_pairs(
    components: Sequence[DistributionSpec],
    probabilities: Sequence[float],
    y_obs: float,
    policy: CrpsPolicy,
) -> tuple[float, list[tuple[DistributionSpec, float]]]:
    """Validation of crps_mixture (moved verbatim): returns (y_val, active (component, weight) pairs)."""
    if not isinstance(policy, CrpsPolicy):
        raise TypeError(f"policy must be a CrpsPolicy, got {type(policy)!r}")
    if not components or len(components) != len(probabilities):
        raise ValueError("crps_mixture requires non-empty components and matching probabilities")

    try:
        y_val = _require_finite_float(y_obs, "y_obs")
    except ValueError as exc:
        raise CrpsNumericalError(str(exc)) from exc
    if y_val < 0.0:
        raise CrpsNumericalError(f"y_obs must be >= 0, got {y_val}")

    raw_probs: list[float] = []
    for comp, prob in zip(components, probabilities, strict=True):
        if not isinstance(comp, DistributionSpec):
            raise TypeError(f"component must be DistributionSpec, got {type(comp)!r}")
        p_val = _require_finite_float(prob, "probability")
        if p_val < 0.0:
            raise ValueError(f"mixture probability mass must be non-negative, got {p_val}")
        raw_probs.append(p_val)

    total_p = math.fsum(raw_probs)
    if not math.isfinite(total_p) or abs(total_p - 1.0) > 1e-12:
        raise ValueError(f"mixture probabilities must sum to 1 within 1e-12, got {total_p:.16g}")

    active_pairs = [
        (comp, p_val / total_p)
        for comp, p_val in zip(components, raw_probs, strict=True)
        if p_val > 0.0
    ]
    if not active_pairs:
        raise ValueError("mixture must contain at least one positive probability weight")
    return y_val, active_pairs


def crps_mixture(
    components: Sequence[DistributionSpec],
    probabilities: Sequence[float],
    y_obs: float,
    *,
    policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    for_selection: bool = False,
) -> CrpsResult:
    """Compute CRPS for the mixture distribution F(s) = sum_N p_N F_N(s) (§4.3, §4.4)."""
    y_val, active_pairs = _mixture_active_pairs(components, probabilities, y_obs, policy)

    if len(active_pairs) == 1:
        single_res = crps_distribution(active_pairs[0][0], y_val, policy=policy)
        if for_selection and single_res.error_estimate_s > policy.selection_abs_cap_s:
            raise CrpsNumericalError(
                f"single-component error {single_res.error_estimate_s:.3e} exceeds selection_abs_cap_s={policy.selection_abs_cap_s:.3e}"
            )
        return single_res

    if all(comp.kind in ("point", "empirical") for comp, _ in active_pairs):
        combined_support: list[float] = []
        combined_probs: list[float] = []
        for comp, weight in active_pairs:
            if comp.kind == "point":
                combined_support.append(comp.parameters[0])
                combined_probs.append(weight)
            else:
                for x_pt, p_pt in zip(comp.support, comp.probabilities, strict=True):
                    combined_support.append(x_pt)
                    combined_probs.append(weight * p_pt)
        emp_spec = DistributionSpec(
            kind="empirical",
            support=tuple(combined_support),
            probabilities=tuple(combined_probs),
        )
        emp_res = crps_distribution(emp_spec, y_val, policy=policy)
        if for_selection and emp_res.error_estimate_s > policy.selection_abs_cap_s:
            raise CrpsNumericalError(
                f"finite-support mixture error {emp_res.error_estimate_s:.3e} exceeds selection_abs_cap_s={policy.selection_abs_cap_s:.3e}"
            )
        return emp_res

    base_tol = min(policy.abs_tol_s, policy.selection_abs_cap_s) if for_selection else policy.abs_tol_s
    tail_budget = 0.25 * base_tol
    interior_budget = 0.50 * base_tol

    def _mixture_tail_bound(u_val: float) -> float:
        return math.fsum(
            weight * distribution_tail_first_moment(comp, u_val)
            for comp, weight in active_pairs
        )

    raw_landmarks: list[float] = [y_val]
    initial_u_candidates: list[float] = [max(y_val, 1e-6)]
    for comp, _ in active_pairs:
        c_pts = _component_landmarks(comp)
        raw_landmarks.extend(c_pts)
        finite_pts = [pt for pt in c_pts if math.isfinite(pt) and pt > 0.0]
        if finite_pts:
            initial_u_candidates.append(max(finite_pts))

    upper_s = max(initial_u_candidates)
    eval_count = 0
    tail_bound = _mixture_tail_bound(upper_s)
    eval_count += len(active_pairs)
    doublings = 0
    while tail_bound > tail_budget:
        doublings += 1
        if doublings > policy.max_tail_doublings:
            raise CrpsNumericalError(
                f"mixture upper-tail bound {tail_bound:.3e} exceeded budget {tail_budget:.3e} after {policy.max_tail_doublings} doublings"
            )
        next_u = upper_s * 2.0
        if not math.isfinite(next_u) or next_u <= upper_s:
            raise CrpsNumericalError(f"mixture upper_s overflow during tail doubling at U={upper_s}")
        upper_s = next_u
        tail_bound = _mixture_tail_bound(upper_s)
        eval_count += len(active_pairs)
        if eval_count > policy.max_evaluations:
            raise CrpsNumericalError(
                f"CRPS tail search exceeded max_evaluations={policy.max_evaluations}"
            )

    landmarks = _merge_sorted_landmarks(raw_landmarks, upper_s)

    def _eval_mixture_panel(s_pt: float, a_panel: float, b_panel: float) -> float:
        is_right_end = (s_pt == b_panel)
        if b_panel <= y_val:
            # On (a_panel, b_panel) subset of (0, y_obs), indicator is 0; integrand is F(s)^2
            cdf_val = math.fsum(
                weight * distribution_cdf(comp, s_pt, left_limit=is_right_end)
                for comp, weight in active_pairs
            )
            if cdf_val < -1e-12 or cdf_val > 1.0 + 1e-12:
                raise CrpsNumericalError(f"mixture CDF out of range [0, 1] at s={s_pt}: {cdf_val}")
            cdf_clamped = min(1.0, max(0.0, cdf_val))
            return cdf_clamped * cdf_clamped
        # On (a_panel, b_panel) subset of (y_obs, U), indicator is 1; integrand is (1 - F(s))^2 = SF(s)^2
        sf_val = math.fsum(
            weight * distribution_sf(comp, s_pt, left_limit=is_right_end)
            for comp, weight in active_pairs
        )
        if sf_val < -1e-12 or sf_val > 1.0 + 1e-12:
            raise CrpsNumericalError(f"mixture SF out of range [0, 1] at s={s_pt}: {sf_val}")
        sf_clamped = min(1.0, max(0.0, sf_val))
        return sf_clamped * sf_clamped

    interior_val, interior_err, total_evals = _adaptive_simpson_panels(
        _eval_mixture_panel,
        landmarks,
        interior_tol_s=interior_budget,
        max_evaluations=policy.max_evaluations,
        max_depth=policy.max_depth,
        initial_evaluations=eval_count,
    )

    roundoff_floor = 16.0 * math.ulp(max(abs(interior_val), y_val, 1.0))
    total_err = interior_err + tail_bound + roundoff_floor
    eps_target = policy.abs_tol_s + policy.rel_tol * abs(interior_val)
    if for_selection:
        eps_target = min(eps_target, policy.selection_abs_cap_s)
    if total_err > eps_target:
        raise CrpsNumericalError(
            f"mixture CRPS error {total_err:.3e} (roundoff={roundoff_floor:.3e}) exceeds target tolerance {eps_target:.3e}"
        )

    return CrpsResult(
        value_s=float(interior_val),
        method="adaptive_simpson_mixture",
        error_estimate_s=float(total_err),
        tail_bound_s=float(tail_bound),
        upper_s=float(upper_s),
        evaluations=total_evals,
        converged=True,
        policy_version=policy.schema_version,
    )


def crps_mixture_dispatch(
    components: Sequence[DistributionSpec],
    probabilities: Sequence[float],
    y_obs: float,
    *,
    policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    for_selection: bool = False,
    implementation: str = CRPS_IMPLEMENTATION_VERSION,
) -> CrpsResult:
    """Per-row CRPS under the signed dispatch rule (b4 record sections 2 "Dispatch rule", 3).

    implementation == CRPS_IMPLEMENTATION_VERSION: exactly crps_mixture (routine id "current").
    implementation == CRPS_IMPLEMENTATION_VERSION_B4: b4 if it covers the mixture and its error
    estimate is <= min(abs_tol_s, selection_abs_cap_s) (routine id "b4"); an uncovered mixture goes
    to crps_mixture (routine id "current"); a b4 failure or an estimate above the target falls back
    to crps_mixture (routine id "current_after_b4_fallback"). Invalid input raises as crps_mixture.
    """
    if implementation == CRPS_IMPLEMENTATION_VERSION:
        return crps_mixture(components, probabilities, y_obs, policy=policy, for_selection=for_selection)
    if implementation != CRPS_IMPLEMENTATION_VERSION_B4:
        raise ValueError(unknown_crps_implementation_message(implementation))
    y_val, active = _mixture_active_pairs(components, probabilities, y_obs, policy)
    if not b4_covers([c for c, _ in active], [w for _, w in active]):
        return crps_mixture(components, probabilities, y_obs, policy=policy, for_selection=for_selection)
    target = min(policy.abs_tol_s, policy.selection_abs_cap_s)
    try:
        r = crps_b4(components, probabilities, y_val, target_abs_s=target)  # module-global lookup
    except (CrpsNumericalError, ArithmeticError, ValueError):
        r = None
    if r is None or not (r.error_estimate_s <= target):
        res = crps_mixture(components, probabilities, y_obs, policy=policy, for_selection=for_selection)
        return dataclasses.replace(res, routine_id=CRPS_ROUTINE_FALLBACK)
    return CrpsResult(value_s=r.value_s, method=B4_METHOD, error_estimate_s=r.error_estimate_s,
                      tail_bound_s=r.tail_bound_s, upper_s=r.upper_s, evaluations=r.component_evals,
                      converged=True, policy_version=policy.schema_version, routine_id=CRPS_ROUTINE_B4)


def crps_from_cdf(
    cdf_fn: Callable[[float], float],
    y_obs: float,
    *,
    upper_s: float | None = None,
    steps: int = 400,
    support_upper_s: float | None = None,
    tail_first_moment_bound: Callable[[float], float] | None = None,
    breakpoints_s: Sequence[float] = (),
    policy: CrpsPolicy | None = None,
) -> float:
    """Compatibility wrapper for CDF callbacks requiring an explicit support or tail-moment contract."""
    if not callable(cdf_fn):
        raise TypeError("cdf_fn must be callable")
    y_val = _require_finite_float(y_obs, "y_obs")
    if y_val < 0.0:
        raise CrpsNumericalError(f"y_obs must be >= 0, got {y_val}")
    _require_positive_int(steps, "steps", minimum=1)
    eff_policy = policy if policy is not None else CrpsPolicy()
    if not isinstance(eff_policy, CrpsPolicy):
        raise TypeError("policy must be a CrpsPolicy or None")

    if support_upper_s is None and tail_first_moment_bound is None:
        raise UnsupportedTailContractError(
            "crps_from_cdf requires support_upper_s or tail_first_moment_bound; observation-only truncation is unsupported"
        )

    eval_count = 0
    sampled_points: list[tuple[float, float]] = []

    def _checked_cdf(s_pt: float) -> float:
        nonlocal eval_count
        eval_count += 1
        if eval_count > eff_policy.max_evaluations:
            raise CrpsNumericalError(f"crps_from_cdf exceeded max_evaluations={eff_policy.max_evaluations}")
        raw = cdf_fn(float(s_pt))
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise CrpsNumericalError(f"cdf_fn returned non-numeric value {raw!r} at s={s_pt}")
        f_val = float(raw)
        if not math.isfinite(f_val):
            raise CrpsNumericalError(f"cdf_fn returned non-finite value {f_val} at s={s_pt}")
        if f_val < -1e-12 or f_val > 1.0 + 1e-12:
            raise CrpsNumericalError(f"cdf_fn returned out-of-range value {f_val} at s={s_pt}")
        clamped = min(1.0, max(0.0, f_val))
        sampled_points.append((float(s_pt), clamped))
        return clamped

    supp_u: float | None = None
    if support_upper_s is not None:
        supp_u = _require_finite_float(support_upper_s, "support_upper_s")
        if supp_u < 0.0:
            raise UnsupportedTailContractError(f"support_upper_s must be >= 0, got {supp_u}")

    explicit_u: float | None = None
    if upper_s is not None:
        explicit_u = _require_finite_float(upper_s, "upper_s")
        if explicit_u < 0.0:
            raise UnsupportedTailContractError(f"upper_s must be >= 0, got {explicit_u}")
        if supp_u is not None and explicit_u < max(supp_u, y_val):
            raise UnsupportedTailContractError(
                f"upper_s={explicit_u} truncates support_upper_s={supp_u} or y_obs={y_val}"
            )

    tail_budget = 0.25 * eff_policy.abs_tol_s
    interior_budget = 0.50 * eff_policy.abs_tol_s
    tail_bound = 0.0

    if tail_first_moment_bound is not None:
        if not callable(tail_first_moment_bound):
            raise TypeError("tail_first_moment_bound must be callable")
        u_cur = max(
            y_val,
            supp_u if supp_u is not None else 0.0,
            explicit_u if explicit_u is not None else 0.0,
            1.0,
        )
        doublings = 0
        while True:
            raw_b = tail_first_moment_bound(u_cur)
            if isinstance(raw_b, bool) or not isinstance(raw_b, (int, float)):
                raise CrpsNumericalError(f"tail_first_moment_bound returned non-numeric value {raw_b!r}")
            b_val = float(raw_b)
            if not math.isfinite(b_val) or b_val < 0.0:
                raise CrpsNumericalError(f"tail_first_moment_bound returned invalid bound {b_val} at U={u_cur}")
            tail_bound = b_val
            if tail_bound <= tail_budget:
                break
            doublings += 1
            if doublings > eff_policy.max_tail_doublings:
                raise CrpsNumericalError(
                    f"tail_first_moment_bound {tail_bound:.3e} exceeded {tail_budget:.3e} after {eff_policy.max_tail_doublings} doublings"
                )
            u_cur *= 2.0
            if not math.isfinite(u_cur):
                raise CrpsNumericalError("upper_s overflow during tail_first_moment_bound doubling")
        final_u = u_cur
    else:
        assert supp_u is not None
        final_u = explicit_u if explicit_u is not None else max(supp_u, y_val)
        check_u = math.nextafter(max(supp_u, final_u), math.inf)
        f_top = _checked_cdf(check_u)
        if f_top < 1.0 - 1e-9:
            raise UnsupportedTailContractError(
                f"cdf_fn({check_u})={f_top} < 1.0 violates declared finite support_upper_s={supp_u}"
            )

    bp_list: list[float] = [0.0, y_val, final_u]
    if supp_u is not None:
        bp_list.append(supp_u)
    for bp in breakpoints_s:
        bp_val = _require_finite_float(bp, "breakpoint")
        if 0.0 <= bp_val <= final_u:
            bp_list.append(bp_val)

    landmarks = _merge_sorted_landmarks(bp_list, final_u)

    def _eval_callback_panel(s_pt: float, a_panel: float, b_panel: float) -> float:
        if s_pt == a_panel:
            probe_s = math.nextafter(a_panel, b_panel)
        elif s_pt == b_panel:
            probe_s = math.nextafter(b_panel, a_panel)
        else:
            probe_s = s_pt
        f_val = _checked_cdf(probe_s)
        indicator = 1.0 if b_panel > y_val and probe_s >= y_val else 0.0
        diff = f_val - indicator
        return diff * diff

    interior_val, interior_err, _ = _adaptive_simpson_panels(
        _eval_callback_panel,
        landmarks,
        interior_tol_s=interior_budget,
        max_evaluations=eff_policy.max_evaluations,
        max_depth=eff_policy.max_depth,
        initial_evaluations=eval_count,
    )

    if len(sampled_points) >= 2:
        sampled_points.sort(key=lambda item: item[0])
        max_seen = sampled_points[0][1]
        for s_pt, f_pt in sampled_points[1:]:
            if f_pt + 1e-9 < max_seen:
                raise CrpsNumericalError(
                    f"cdf_fn violated monotonicity: f({s_pt})={f_pt} < prior value {max_seen}"
                )
            max_seen = max(max_seen, f_pt)

    total_err = interior_err + tail_bound
    eps_target = eff_policy.abs_tol_s + eff_policy.rel_tol * abs(interior_val)
    if total_err > eps_target:
        raise CrpsNumericalError(
            f"crps_from_cdf error {total_err:.3e} exceeds target tolerance {eps_target:.3e}"
        )
    return float(interior_val)


# ---------------------------------------------------------------------------------------------
# Option b4 (signed record docs/decisions/2026-12-04-paper1-crps-b4-record.md, section 2): a fast
# online CRPS for scale mixtures. Port of the prototype of record
# docs/evidence/sample-size-planning-2026-12-04/crps-b4/crps_b4_r5.py (sha256 cde8c66c...8274),
# operation for operation, so every value is bit-identical to the prototype.
#
# Record section 2, what is computed: CRPS(F, y) = int_0^y F(s)^2 ds + int_y^inf (1 - F(s))^2 ds,
# for the online mixture F = sum_N p_N F_N built by online_mixture_components, exactly as now.
#
# Record section 2, how:
# - "The integral is taken in t = log s, on a fixed composite Gauss-Kronrod 7/15 grid, with a
#   breakpoint at log y. Panel width is 0.5 x the base distribution's log-scale half-width."
# - Every online mixture of the families is a scale mixture: one shape, the scale varying with N,
#   so every component is the same base CDF G shifted in log s (lognormal G(v) = Phi(v / sigma);
#   gamma G(v) = P(k, e^v); weibull G(v) = 1 - exp(-e^{k v})). At each node only the components
#   whose CDF is not yet 0 or 1 (truncation 1e-17) are evaluated; the parts outside the support
#   [e^A, e^B] are added in closed form.
# - Gamma uses a cubic-Hermite table of P(k, e^v), checked at every cell midpoint (target 1e-13).
#
# Record section 2, error budget per row (returned as error_estimate_s, like the current routine):
#   quad  = sum over panels of |K15 - G7|;
#   tail  = the current routine's tail bound sum_n p_n E[X_n 1{X_n > e^B}], doubled when y >= e^B;
#   trunc = 4e-17 * e^B;   table = 2 * eps_tab * e^B (gamma only; eps_tab = 4 x measured midpoint
#   error);   roundoff = 256 * ulp(max(|value|, y, 1)) (amendment A1, signed 2026-12-05; was 16).
# "Gamma large-y term (fixed in revision 2): the table and truncation terms are scaled by e^B, and
# the tail term is doubled when y >= e^B." If the total exceeds the target (selection cap 1e-8) the
# panel width is halved (at most B4_MAX_REFINE times); if the non-quadrature part alone exceeds
# the target, or refinement is exhausted, B4BudgetExceeded is raised (the caller falls back).
# crps_b4 is called only by crps_mixture_dispatch (record section 3).
# ---------------------------------------------------------------------------------------------

B4_TRUNC_EPS = 1e-17
B4_PANEL_C = 0.5
B4_MAX_REFINE = 4
B4_TABLE_TOL = 1e-13
B4_METHOD = "b4_gk7_15_log_scale_mixture"


class B4BudgetExceeded(CrpsNumericalError):
    """Raised when the b4 error budget cannot meet the target (the caller falls back)."""


# Gauss-Kronrod 7/15 on [-1, 1] (QUADPACK qk15). Kronrod abscissae xgk[0..7] (xgk[7] = 0),
# Kronrod weights wgk, Gauss-7 weights wg for xgk[1], xgk[3], xgk[5], xgk[7].
_B4_XGK = (0.991455371120812639206854697526329, 0.949107912342758524526189684047851,
           0.864864423359769072789712788640926, 0.741531185599394439863864773280788,
           0.586087235467691130294144845693013, 0.405845151377397166906606412076961,
           0.207784955007898467600689403773245, 0.000000000000000000000000000000000)
_B4_WGK = (0.022935322010529224963732008058970, 0.063092092629978553290700663189204,
           0.104790010322250183839876322541518, 0.140653259715525918745189590510238,
           0.169004726639267902826583426598550, 0.190350578064785409913256402421014,
           0.204432940075298892414161999234649, 0.209482141084727828012999174891714)
_B4_WG = (0.129484966168869693270611432679082, 0.279705391489276667901467771423780,
          0.381830050505118944950369775488975, 0.417959183673469387755102040816327)
# node list on [-1,1] with (kronrod weight, gauss weight)
_B4_NODES: tuple[tuple[float, float, float], ...] = tuple(
    [(-_B4_XGK[i], _B4_WGK[i], (_B4_WG[i // 2] if i % 2 == 1 else 0.0)) for i in range(7)]
    + [(0.0, _B4_WGK[7], _B4_WG[3])]
    + [(_B4_XGK[i], _B4_WGK[i], (_B4_WG[i // 2] if i % 2 == 1 else 0.0)) for i in range(6, -1, -1)]
)


def b4_gk15_selfcheck() -> float:
    """Max abs error of K15 on x^d (d <= 22) and G7 on x^d (d <= 13) over [-1, 1]."""
    worst = 0.0
    for d in range(23):
        exact = 0.0 if d % 2 else 2.0 / (d + 1)
        k = math.fsum(wk * x**d for x, wk, _ in _B4_NODES)
        worst = max(worst, abs(k - exact))
        if d <= 13:
            g = math.fsum(wg * x**d for x, _, wg in _B4_NODES)
            worst = max(worst, abs(g - exact))
    return worst


@dataclass(frozen=True, slots=True)
class _B4GammaTable:
    k: float
    v0: float
    h: float
    vals: tuple[float, ...]
    slopes: tuple[float, ...]  # dG/dv * h
    v_lo: float
    v_hi: float
    max_mid_err: float
    halfwidth: float


# Keyed by the float shape k; the table is a pure function of k, so cache order cannot change a value.
_B4_GAMMA_CACHE: dict[float, _B4GammaTable] = {}


def _b4_gamma_dens_v(k: float, v: float, lg: float) -> float:
    # dG/dv = x^k e^{-x} / Gamma(k), x = e^v
    x = math.exp(v)
    a = k * v - x - lg
    return math.exp(a) if a > -745.0 else 0.0


def _b4_gamma_table(k: float) -> _B4GammaTable:
    tab = _B4_GAMMA_CACHE.get(k)
    if tab is not None:
        return tab
    lg = math.lgamma(k)
    # window in v = log(x): find where P < eps (left) and Q < eps (right)
    v_med = math.log(max(k - 1.0 / 3.0, 1e-3))
    step = 0.05
    v_lo = v_med
    while regularized_gamma_pq(k, math.exp(v_lo))[0] > B4_TRUNC_EPS:
        v_lo -= step
    v_hi = v_med
    while regularized_gamma_pq(k, math.exp(v_hi))[1] > B4_TRUNC_EPS:
        v_hi += step
    w = _b4_quantile_halfwidth(lambda v: regularized_gamma_pq(k, math.exp(v))[0], v_lo, v_hi)
    h = w / 256.0
    while True:
        n = math.ceil((v_hi - v_lo) / h) + 1
        vs = [v_lo + i * h for i in range(n)]
        vals = [regularized_gamma_pq(k, math.exp(v))[0] for v in vs]
        slopes = [_b4_gamma_dens_v(k, v, lg) * h for v in vs]
        worst = 0.0
        for i in range(n - 1):
            vm = vs[i] + 0.5 * h
            exact = regularized_gamma_pq(k, math.exp(vm))[0]
            approx = 0.5 * (vals[i] + vals[i + 1]) + 0.125 * (slopes[i] - slopes[i + 1])
            worst = max(worst, abs(approx - exact))
        if worst <= B4_TABLE_TOL or h < w / 8192.0:
            break
        h *= 0.5
    tab = _B4GammaTable(k, v_lo, h, tuple(vals), tuple(slopes), v_lo, vs[-1], worst, w)
    _B4_GAMMA_CACHE[k] = tab
    return tab


def _b4_quantile_halfwidth(cdf: Callable[[float], float], lo: float, hi: float) -> float:
    def q(p: float) -> float:
        a, b = lo, hi
        for _ in range(80):
            m = 0.5 * (a + b)
            if cdf(m) < p:
                a = m
            else:
                b = m
        return 0.5 * (a + b)

    return 0.5 * (q(0.8413447460685429) - q(0.15865525393145707))


@dataclass(frozen=True, slots=True)
class B4Result:
    value_s: float
    error_estimate_s: float
    quad_err_s: float
    tail_bound_s: float
    trunc_bound_s: float
    table_bound_s: float
    roundoff_s: float
    upper_s: float  # e^B, the upper end of the windowed support
    panels: int
    nodes: int
    component_evals: int
    refinements: int
    h: float


def b4_covers(components: Sequence[DistributionSpec], probabilities: Sequence[float]) -> bool:
    """True when crps_b4 covers the mixture: the checks of the prototype's _prepare
    (crps_b4_r5.py:202-219) plus at least two positive weights. Never raises on validated
    DistributionSpec input with numeric weights."""
    if len(components) != len(probabilities):
        return False
    pairs = [(c, float(p)) for c, p in zip(components, probabilities, strict=True) if p > 0.0]
    if len(pairs) < 2:
        return False
    tot = math.fsum(p for _, p in pairs)
    if abs(tot - 1.0) > 1e-12:
        return False
    kind = pairs[0][0].kind
    if kind not in ("lognormal", "gamma", "weibull"):
        return False
    shape_idx = 1 if kind == "lognormal" else 0
    shape = pairs[0][0].parameters[shape_idx]
    for c, _ in pairs:
        if c.kind != kind or c.parameters[shape_idx] != shape:
            return False
    return not (kind == "lognormal" and shape <= 0.0)


def _b4_prepare(components: Sequence[DistributionSpec], probabilities: Sequence[float]):
    pairs = [(c, float(p)) for c, p in zip(components, probabilities, strict=True) if p > 0.0]
    if not pairs:
        raise ValueError("no positive weight")
    tot = math.fsum(p for _, p in pairs)
    if abs(tot - 1.0) > 1e-12:
        raise ValueError(f"probabilities must sum to 1 within 1e-12, got {tot!r}")
    kind = pairs[0][0].kind
    if kind not in ("lognormal", "gamma", "weibull"):
        raise NotImplementedError(f"b4 covers lognormal/gamma/weibull, got {kind}")
    shape_idx = 1 if kind == "lognormal" else 0
    shape = pairs[0][0].parameters[shape_idx]
    for c, _ in pairs:
        if c.kind != kind or c.parameters[shape_idx] != shape:
            raise NotImplementedError("b4 requires a common family and shape (scale mixture)")
    if kind == "lognormal":
        if shape <= 0.0:
            raise NotImplementedError("sigma = 0 not covered")
        locs = [c.parameters[0] for c, _ in pairs]
    else:
        locs = [math.log(c.parameters[1]) for c, _ in pairs]
    order = sorted(range(len(pairs)), key=lambda i: locs[i])
    m = [locs[i] for i in order]
    p = [pairs[i][1] / tot for i in order]
    comps = [pairs[i][0] for i in order]
    prefix = [0.0]
    for pv in p:
        prefix.append(prefix[-1] + pv)
    # exact-ish suffix masses (avoid 1 - prefix cancellation)
    suffix = [0.0] * (len(p) + 1)
    for i in range(len(p) - 1, -1, -1):
        suffix[i] = suffix[i + 1] + p[i]
    return kind, shape, m, p, comps, prefix, suffix


def crps_b4(
    components: Sequence[DistributionSpec],
    probabilities: Sequence[float],
    y_obs: float,
    *,
    target_abs_s: float = 1e-8,
    panel_c: float = B4_PANEL_C,
) -> B4Result:
    """b4 online CRPS of a scale mixture (record section 2). Raises B4BudgetExceeded when the
    error budget exceeds target_abs_s; ValueError / NotImplementedError on uncovered input."""
    y = float(y_obs)
    if not math.isfinite(y) or y < 0.0:
        raise ValueError(f"y_obs must be finite and >= 0, got {y_obs!r}")
    kind, shape, m, p, comps, prefix, suffix = _b4_prepare(components, probabilities)

    table_eps = 0.0
    if kind == "lognormal":
        sig = shape
        v_lo, v_hi = -8.5 * sig, 8.5 * sig  # 0.5 erfc(8.5 / sqrt2) = 9.5e-18
        w = sig
        inv = 1.0 / (sig * _SQRT2)

        def window_sum(t: float, i0: int, i1: int, upper: bool) -> float:
            erfc = math.erfc
            acc = 0.0
            if upper:  # sum p (1 - G)
                for i in range(i0, i1):
                    acc += p[i] * erfc((t - m[i]) * inv)
            else:
                for i in range(i0, i1):
                    acc += p[i] * erfc((m[i] - t) * inv)
            return 0.5 * acc
    elif kind == "weibull":
        kw = shape
        v_lo = math.log(B4_TRUNC_EPS) / kw  # 1 - exp(-e^{kv}) <= e^{kv} <= 1e-17
        v_hi = math.log(-math.log(B4_TRUNC_EPS)) / kw  # exp(-e^{kv}) <= 1e-17
        w = _b4_quantile_halfwidth(lambda v: -math.expm1(-math.exp(kw * v)), v_lo, v_hi)

        def window_sum(t: float, i0: int, i1: int, upper: bool) -> float:
            exp, expm1 = math.exp, math.expm1
            acc = 0.0
            if upper:
                for i in range(i0, i1):
                    acc += p[i] * exp(-exp(kw * (t - m[i])))
            else:
                for i in range(i0, i1):
                    acc += p[i] * -expm1(-exp(kw * (t - m[i])))
            return acc
    else:  # gamma
        tab = _b4_gamma_table(shape)
        v_lo, v_hi, w = tab.v_lo, tab.v_hi, tab.halfwidth
        table_eps = 4.0 * tab.max_mid_err
        v0, hinv, vals, sl = tab.v0, 1.0 / tab.h, tab.vals, tab.slopes
        nlast = len(vals) - 1

        def window_sum(t: float, i0: int, i1: int, upper: bool) -> float:
            acc = 0.0
            for i in range(i0, i1):
                u = (t - m[i] - v0) * hinv
                j = int(u)
                if j >= nlast:
                    g = 1.0
                elif j < 0:
                    g = 0.0
                else:
                    s_ = u - j
                    s2 = s_ * s_
                    s3 = s2 * s_
                    g = ((2 * s3 - 3 * s2 + 1) * vals[j] + (s3 - 2 * s2 + s_) * sl[j]
                         + (-2 * s3 + 3 * s2) * vals[j + 1] + (s3 - s2) * sl[j + 1])
                acc += p[i] * g
            if upper:
                return (suffix[i0] - suffix[i1]) - acc
            return acc

    a_sup = m[0] + v_lo
    b_sup = m[-1] + v_hi
    e_a, e_b = math.exp(a_sup), math.exp(b_sup)

    evals = 0

    def integrand(t: float, upper: bool) -> float:
        nonlocal evals
        # components with t - m_i > v_hi -> G = 1 ; t - m_i < v_lo -> G = 0
        i0 = bisect.bisect_left(m, t - v_hi)  # m[i] < t - v_hi for i < i0
        i1 = bisect.bisect_right(m, t - v_lo)  # m[i] > t - v_lo for i >= i1
        evals += i1 - i0
        if upper:
            sf = suffix[i1] + window_sum(t, i0, i1, True)
            sf = min(1.0, max(0.0, sf))
            return math.exp(t) * sf * sf
        cdf = prefix[i0] + window_sum(t, i0, i1, False)
        cdf = min(1.0, max(0.0, cdf))
        return math.exp(t) * cdf * cdf

    def integrate(lo: float, hi: float, upper: bool, h: float) -> tuple[float, float, int]:
        if hi <= lo:
            return 0.0, 0.0, 0
        npan = max(1, math.ceil((hi - lo) / h))
        hp = (hi - lo) / npan
        tot_k = 0.0
        tot_e = 0.0
        for j in range(npan):
            a = lo + j * hp
            c = a + 0.5 * hp
            r = 0.5 * hp
            sk = 0.0
            sg = 0.0
            for x, wk, wg in _B4_NODES:
                f = integrand(c + r * x, upper)
                sk += wk * f
                sg += wg * f
            tot_k += r * sk
            tot_e += r * abs(sk - sg)
        return tot_k, tot_e, npan

    tail_raw = math.fsum(pv * distribution_tail_first_moment(c, e_b) for c, pv in zip(comps, p, strict=True))
    tail = tail_raw if y < e_b else 2.0 * tail_raw
    trunc = 4.0 * B4_TRUNC_EPS * e_b  # F error <= 1e-17 per point on [e^A, e^B] and on (y, e^A)
    table_b = 2.0 * table_eps * e_b  # table used only on [e^A, e^B]

    h = panel_c * w
    for refine in range(B4_MAX_REFINE + 1):
        evals = 0
        if y <= e_a:
            closed = e_a - y
            vk, ve, np_ = integrate(a_sup, b_sup, True, h)
        elif y >= e_b:
            closed = y - e_b
            vk, ve, np_ = integrate(a_sup, b_sup, False, h)
        else:
            ly = math.log(y)
            closed = 0.0
            v1, e1, n1 = integrate(a_sup, ly, False, h)
            v2, e2, n2 = integrate(ly, b_sup, True, h)
            vk, ve, np_ = v1 + v2, e1 + e2, n1 + n2
        roundoff = B4_ROUNDOFF_ULPS * math.ulp(max(abs(closed + vk), y, 1.0))  # amendment A1.2
        fixed_err = tail + trunc + table_b + roundoff
        total_err = ve + fixed_err
        if total_err <= target_abs_s:
            break
        if fixed_err > target_abs_s:
            raise B4BudgetExceeded(f"b4 non-quadrature budget {fixed_err:.3e} > target {target_abs_s:.3e}")
        h *= 0.5
    else:
        raise B4BudgetExceeded(f"b4 error budget {total_err:.3e} > target {target_abs_s:.3e} after refinement")
    value = closed + vk
    if not math.isfinite(value) or not math.isfinite(total_err):
        raise B4BudgetExceeded(f"b4 produced a non-finite value {value!r} or error estimate {total_err!r}")
    return B4Result(value_s=value, error_estimate_s=total_err, quad_err_s=ve, tail_bound_s=tail,
                    trunc_bound_s=trunc, table_bound_s=table_b, roundoff_s=roundoff, upper_s=e_b,
                    panels=np_, nodes=15 * np_, component_evals=evals, refinements=refine, h=h)


# ---------------------------------------------------------------------------------------------
# D-R5 option b1 (decision record 2026-11-13-paper1-crps-runtime, signed): the same per-row
# crps_mixture over worker processes, results reassembled in input order, optionally persisted
# per row so an interrupted run resumes. Bit-identical to the serial loop: every row is computed by
# the unchanged function on the same inputs. Configured at run time only (never part of a frozen
# manifest): PAPER1_CRPS_WORKERS (default 1, serial) and PAPER1_CRPS_CACHE_DIR (default off).
#
# b4 (signed record docs/decisions/2026-12-04-paper1-crps-b4-record.md, section 2): every row goes
# through crps_mixture_dispatch with the run's implementation id. The id is part of the resume key,
# so one store never mixes implementations: v2 keys keep schema "paper1-crps-task-v1" and the same
# fields (byte-identical, so pre-b4 stores still resume); b4 keys use "paper1-crps-task-v2" and add
# "implementation". A stored line without routine_id is a pre-b4 v2 line and loads as "current".
# ---------------------------------------------------------------------------------------------

CRPS_WORKERS_ENV = "PAPER1_CRPS_WORKERS"
CRPS_CACHE_DIR_ENV = "PAPER1_CRPS_CACHE_DIR"
_CRPS_STORE_NAME = "crps-results.jsonl"
_CRPS_TASK_SCHEMA = "paper1-crps-task-v1"
_CRPS_TASK_SCHEMA_B4 = "paper1-crps-task-v2"


def crps_parallel_settings() -> tuple[int, str | None]:
    """(workers >= 1, cache directory or None) from the environment."""
    import os

    raw = os.environ.get(CRPS_WORKERS_ENV, "1").strip() or "1"
    workers = int(raw)
    if workers < 1:
        raise ValueError(f"{CRPS_WORKERS_ENV} must be >= 1, got {raw!r}")
    cache = os.environ.get(CRPS_CACHE_DIR_ENV, "").strip() or None
    return workers, cache


def crps_parallel_enabled() -> bool:
    workers, cache = crps_parallel_settings()
    return workers > 1 or cache is not None


def _crps_task_key(
    components: Sequence[DistributionSpec], probabilities: Sequence[float], y_obs: float,
    policy: CrpsPolicy, for_selection: bool, implementation: str = CRPS_IMPLEMENTATION_VERSION,
) -> str:
    import hashlib
    import json
    from dataclasses import asdict

    if implementation not in CRPS_IMPLEMENTATIONS:
        raise ValueError(unknown_crps_implementation_message(implementation))
    payload = {
        "schema": _CRPS_TASK_SCHEMA,
        "components": [asdict(c) for c in components],
        "probabilities": [float(p) for p in probabilities],
        "y_obs": float(y_obs),
        "policy": asdict(policy),
        "for_selection": bool(for_selection),
    }
    if implementation != CRPS_IMPLEMENTATION_VERSION:  # v2 payload stays byte-identical
        payload["schema"] = _CRPS_TASK_SCHEMA_B4
        payload["implementation"] = implementation
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _crps_chunk(
    args: tuple[list[tuple[int, tuple, tuple, float]], CrpsPolicy, bool, str],
) -> list[tuple[int, object]]:
    """Worker: compute a chunk; returns (index, CrpsResult or the raised exception)."""
    chunk, policy, for_selection, implementation = args
    out: list[tuple[int, object]] = []
    for idx, comps, probs, y in chunk:
        try:
            out.append((idx, crps_mixture_dispatch(comps, probs, y, policy=policy, for_selection=for_selection,
                                                   implementation=implementation)))
        except Exception as exc:  # noqa: BLE001 - re-raised in the parent, in input order
            out.append((idx, exc))
    return out


class _CrpsStore:
    """Append-only JSONL of per-row results keyed by the task SHA-256 (resume after interruption)."""

    def __init__(self, directory: str) -> None:
        import json
        from pathlib import Path

        self.path = Path(directory) / _CRPS_STORE_NAME
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.results: dict[str, CrpsResult] = {}
        if self.path.is_file():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                    self.results[str(rec["key"])] = CrpsResult(**rec["result"])
                except (ValueError, KeyError, TypeError):
                    continue  # a line cut by an interruption is recomputed
        self._fh = self.path.open("a", encoding="utf-8")

    def put(self, key: str, result: CrpsResult) -> None:
        import json
        import os
        from dataclasses import asdict

        self._fh.write(json.dumps({"key": key, "result": asdict(result)}, sort_keys=True, allow_nan=False) + "\n")
        self._fh.flush()
        os.fsync(self._fh.fileno())
        self.results[key] = result

    def close(self) -> None:
        self._fh.close()


def crps_mixture_many(
    tasks: Sequence[tuple[Sequence[DistributionSpec], Sequence[float], float]],
    *,
    policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    for_selection: bool = False,
    workers: int | None = None,
    cache_dir: str | None = None,
    implementation: str = CRPS_IMPLEMENTATION_VERSION,
) -> list[CrpsResult]:
    """``[crps_mixture_dispatch(c, p, y, policy=policy, for_selection=for_selection,
    implementation=implementation) for c, p, y in tasks]``; for the default (v2) implementation
    that is exactly ``crps_mixture``.

    Same results in the same order; the first failing task (by input order) re-raises its error.
    ``workers`` / ``cache_dir`` default to :func:`crps_parallel_settings`. The implementation id is
    part of the resume key (see :func:`_crps_task_key`).
    """
    if implementation not in CRPS_IMPLEMENTATIONS:
        raise ValueError(unknown_crps_implementation_message(implementation))
    env_workers, env_cache = crps_parallel_settings()
    workers = env_workers if workers is None else int(workers)
    cache_dir = env_cache if cache_dir is None else cache_dir
    n = len(tasks)
    results: list[object] = [None] * n
    store = _CrpsStore(cache_dir) if cache_dir else None
    keys: list[str] = []
    try:
        if store is not None:
            keys = [_crps_task_key(c, p, y, policy, for_selection, implementation) for c, p, y in tasks]
            for i, k in enumerate(keys):
                if k in store.results:
                    results[i] = store.results[k]
        todo = [i for i in range(n) if results[i] is None]

        def _record(idx: int, value: object) -> None:
            results[idx] = value
            if store is not None and isinstance(value, CrpsResult):
                store.put(keys[idx], value)

        if workers <= 1 or len(todo) < 2:
            for i in todo:
                c, p, y = tasks[i]
                try:
                    _record(i, crps_mixture_dispatch(c, p, y, policy=policy, for_selection=for_selection,
                                                     implementation=implementation))
                except Exception as exc:  # noqa: BLE001 - re-raised below, as the serial loop would
                    results[i] = exc
                    break  # serial order: nothing after the first failure is computed
        else:
            import multiprocessing as mp
            from concurrent.futures import ProcessPoolExecutor, as_completed

            size = max(1, min(64, len(todo) // (workers * 4) or 1))
            chunks = [
                [(i, tuple(tasks[i][0]), tuple(tasks[i][1]), float(tasks[i][2])) for i in todo[j:j + size]]
                for j in range(0, len(todo), size)
            ]
            with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as pool:
                futures = [pool.submit(_crps_chunk, (chunk, policy, for_selection, implementation)) for chunk in chunks]
                for fut in as_completed(futures):
                    for idx, value in fut.result():
                        _record(idx, value)
    finally:
        if store is not None:
            store.close()
    for value in results:
        if isinstance(value, BaseException):
            raise value
    return results  # type: ignore[return-value]


# D-R5 b3 (decision record 2026-11-13-paper1-crps-runtime.md, section 5, signed 2026-11-14):
# the online CRPS is scored on at most CRPS_SUBSAMPLE_MAX_ROWS_PER_RUN rows of each run. The rows
# are chosen by a hash of (tag, run_id, request_id); no random-number generator, no dependence on
# row order or on data values. Oracle CRPS and every queue, tail and deadline prediction use all rows.
CRPS_SUBSAMPLE_TAG = "paper1-dr5-crps-subsample-v1"
CRPS_SUBSAMPLE_MAX_ROWS_PER_RUN = 500
CRPS_SUBSAMPLE_BOOTSTRAP_REPLICATES = 2000
CRPS_SUBSAMPLE_INTERVAL_LEVEL = 0.95


def crps_subsample_rank(run_id: str, request_id: str) -> str:
    """Hex SHA-256 of 'tag|run_id|request_id' (UTF-8); rows with the smallest digests are kept."""
    import hashlib

    return hashlib.sha256(f"{CRPS_SUBSAMPLE_TAG}|{run_id}|{request_id}".encode()).hexdigest()


def crps_subsample_request_ids(
    run_id: str,
    request_ids: Sequence[object],
    *,
    max_rows: int | None = None,
) -> frozenset[str] | None:
    """Request ids of one run whose online CRPS is scored.

    Returns None when the run has at most max_rows eligible rows (all rows are scored, ids are not
    needed). Otherwise every eligible row needs a unique non-empty string request_id, and the
    max_rows ids with the smallest crps_subsample_rank are returned.
    """
    if max_rows is None:
        max_rows = CRPS_SUBSAMPLE_MAX_ROWS_PER_RUN
    if max_rows < 1:
        raise ValueError(f"max_rows must be >= 1, got {max_rows}")
    if len(request_ids) <= max_rows:
        return None
    ids: list[str] = []
    for rid in request_ids:
        if not isinstance(rid, str) or not rid:
            raise ValueError(
                f"run {run_id!r} has {len(request_ids)} rows eligible for online CRPS (> {max_rows}); "
                "the subsample needs a non-empty string request_id on every such row"
            )
        ids.append(rid)
    if len(set(ids)) != len(ids):
        raise ValueError(
            f"run {run_id!r}: request_id values are not unique among rows eligible for online CRPS; "
            "the subsample cannot be defined"
        )
    ranked = sorted(ids, key=lambda rid: (crps_subsample_rank(run_id, rid), rid))
    return frozenset(ranked[:max_rows])


def crps_subsample_mean(
    values_by_run: Mapping[str, Sequence[float]], weight_by_run: Mapping[str, float]
) -> float:
    """Weighted mean of per-run means: sum_r w_r * mean_r / sum_r w_r."""
    num: list[float] = []
    den: list[float] = []
    for run_id in sorted(values_by_run):
        vals = values_by_run[run_id]
        if not vals:
            raise ValueError(f"run {run_id!r} has no online CRPS values")
        w = float(weight_by_run[run_id])
        if not (w > 0.0 and math.isfinite(w)):
            raise ValueError(f"run {run_id!r} has invalid weight {w!r}")
        num.append(w * (math.fsum(vals) / len(vals)))
        den.append(w)
    if not den:
        raise ValueError("no runs to average")
    return math.fsum(num) / math.fsum(den)


def crps_subsample_interval(
    values_by_run: Mapping[str, Sequence[float]],
    weight_by_run: Mapping[str, float],
    *,
    label: str,
    replicates: int = CRPS_SUBSAMPLE_BOOTSTRAP_REPLICATES,
    level: float = CRPS_SUBSAMPLE_INTERVAL_LEVEL,
) -> dict[str, object]:
    """Resampling interval of crps_subsample_mean: rows are resampled with replacement inside each
    run (the run is the stratum; the weights stay fixed). Percentile interval over the sorted
    replicate means b_(1) <= ... <= b_(R): lower = b_(floor(R*(1-level)/2)+1), upper =
    b_(ceil(R*(1+level)/2)). The seed is the first 16 hex digits of
    SHA-256('tag|bootstrap|label|run ids in sorted order'), so it depends on no data value."""
    import hashlib
    import random

    if replicates < 2:
        raise ValueError(f"replicates must be >= 2, got {replicates}")
    if not 0.0 < level < 1.0:
        raise ValueError(f"level must be in (0, 1), got {level}")
    run_ids = sorted(values_by_run)
    seed_text = "|".join((CRPS_SUBSAMPLE_TAG, "bootstrap", label, *run_ids))
    seed_hex = hashlib.sha256(seed_text.encode()).hexdigest()[:16]
    rng = random.Random(int(seed_hex, 16))
    weights = [float(weight_by_run[r]) for r in run_ids]
    w_total = math.fsum(weights)
    point = crps_subsample_mean(values_by_run, weight_by_run)
    reps: list[float] = []
    for _ in range(replicates):
        parts: list[float] = []
        for r, w in zip(run_ids, weights, strict=True):
            vals = values_by_run[r]
            draw = rng.choices(vals, k=len(vals))
            parts.append(w * (math.fsum(draw) / len(draw)))
        reps.append(math.fsum(parts) / w_total)
    reps.sort()
    lo_idx = math.floor(replicates * (1.0 - level) / 2.0)
    hi_idx = math.ceil(replicates * (1.0 + level) / 2.0) - 1
    return {
        "method": "WITHIN_RUN_ROW_BOOTSTRAP_PERCENTILE",
        "level": level,
        "replicates": replicates,
        "seed_hex": seed_hex,
        "point_s": point,
        "lower_s": reps[lo_idx],
        "upper_s": reps[min(hi_idx, replicates - 1)],
    }


def crps_subsample_block(
    values_by_run: Mapping[str, Sequence[float]],
    eligible_by_run: Mapping[str, int],
    weight_by_run: Mapping[str, float],
    *,
    label: str,
) -> dict[str, object]:
    """Report block for one mean online CRPS scored on the b3 subsample."""
    return {
        "rule": CRPS_SUBSAMPLE_TAG,
        "max_rows_per_run": CRPS_SUBSAMPLE_MAX_ROWS_PER_RUN,
        "rows_scored_by_run": {r: len(values_by_run[r]) for r in sorted(values_by_run)},
        "rows_eligible_by_run": {r: int(eligible_by_run[r]) for r in sorted(values_by_run)},
        "interval": crps_subsample_interval(values_by_run, weight_by_run, label=label),
    }
