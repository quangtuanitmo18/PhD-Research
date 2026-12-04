from __future__ import annotations

import hashlib
import json
import math
from contextlib import contextmanager
from fractions import Fraction
from typing import TYPE_CHECKING

from analysis.main.length_model import AnalysisContract, LengthModel, fit_length
from analysis.main.probability_scores import CrpsNumericalError, CrpsPolicy
from analysis.main.service_model import (
    FreezeContext,
    ModelManifest,
    ServiceModel,
    build_default_feature_policy,
    compute_analysis_source_digests,
    freeze_models,
    select_service_family,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Mapping, Sequence

# Reference constants from §5 of 2026-10-26-t8-model-freeze-crps-implementation-plan.md
ORACLE_EXP_SCALE2_Y1 = 0.4261226388505336944151981399647218138
ORACLE_EXP_MIX_1_10_Y1 = 2.441160082034205667352406867686370661
ORACLE_LN_MU0_SIGMA2_Y1 = 0.826088662765524

_DEFAULT_CONTRACT = AnalysisContract()
_DEFAULT_CRPS_POLICY = CrpsPolicy()


class UnreadableFinal:
    """Sentinel FINAL container that fails immediately if inspected before manifest verification."""

    def __iter__(self) -> Iterator[Mapping[str, object]]:
        raise AssertionError("FINAL iterated before verification")

    def __len__(self) -> int:
        raise AssertionError("FINAL sized before verification")

    def __getitem__(self, key: object) -> Mapping[str, object]:
        raise AssertionError(f"FINAL indexed ({key!r}) before verification")

    def __bool__(self) -> bool:
        raise AssertionError("FINAL truth-tested before verification")


def make_synthetic_train_and_selection_rows(
    *,
    num_rows: int = 24,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Generate deterministic OFFLINE_SYNTHETIC TRAIN and SELECTION rows."""
    train: list[dict[str, object]] = []
    selection: list[dict[str, object]] = []
    tasks = ("SYNTHETIC_RETRIEVAL", "BOUNDED_SUMMARIZATION", "TEXT_CONTINUATION")
    for idx in range(num_rows):
        n_tok = 4 + (idx % 5)
        c_adm = 1 + (idx % 4)
        q_adm = idx % 3
        mode = "FIXED_LENGTH" if idx % 2 == 0 else "NATURAL_EOS"
        task = tasks[idx % 3]
        service_s = 0.05 * (64.0 / 32.0) + 0.04 * n_tok * (1.0 + 0.08 * (c_adm - 1)) + 0.005 * q_adm
        base_row: dict[str, object] = {
            "run_id": f"run-train-{idx % 3}",
            "split": "TRAIN",
            "generation_mode": mode,
            "input_tokens": 64 + 16 * (idx % 3),
            "output_max_tokens": 8,
            "output_tokens": 8 if mode == "FIXED_LENGTH" else n_tok,
            "c_adm": c_adm,
            "q_adm": q_adm,
            "task_class": task,
            "service_s": service_s,
        }
        train.append(base_row)
        selection.append(
            {
                **base_row,
                "run_id": f"run-sel-{idx % 3}",
                "split": "SELECTION",
                "service_s": service_s * (1.0 + 0.02 * ((idx % 3) - 1)),
            }
        )
    return train, selection


def make_t8_selection_fixture() -> tuple[list[dict[str, object]], list[dict[str, object]], LengthModel]:
    """Return synthetic (train_rows, selection_rows, fitted_length_model) for T8 selection tests."""
    train, selection = make_synthetic_train_and_selection_rows()
    contract = AnalysisContract()
    length_model = fit_length(train, contract)
    return train, selection, length_model


def _rows_sha256(rows: Sequence[Mapping[str, object]]) -> str:
    serialized = json.dumps(
        list(rows),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def make_t8_freeze_context(
    train_rows: Sequence[Mapping[str, object]],
    selection_rows: Sequence[Mapping[str, object]],
    *,
    service_contract: AnalysisContract = _DEFAULT_CONTRACT,
    length_contract: AnalysisContract = _DEFAULT_CONTRACT,
    deadlines_s: Sequence[float] = (0.5, 1.0, 2.0),
    crps_policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
    s0_identity: Mapping[str, object] | None = None,
) -> FreezeContext:
    """Build a valid FreezeContext for OFFLINE_SYNTHETIC test fixtures."""
    source_digests, lock_sha = compute_analysis_source_digests()
    train_runs = sorted({str(r.get("run_id", "default")) for r in train_rows})
    sel_runs = sorted({str(r.get("run_id", "default")) for r in selection_rows})
    return FreezeContext(
        feature_policy=build_default_feature_policy(service_contract, length_contract),
        selection_provenance={
            "train_split_sha256": _rows_sha256(train_rows),
            "selection_split_sha256": _rows_sha256(selection_rows),
            "train_run_ids": train_runs,
            "selection_run_ids": sel_runs,
            "evidence_kind": "OFFLINE_SYNTHETIC",
        },
        source_file_digests=source_digests,
        dependency_lock_sha256=lock_sha,
        evaluation_policy={
            "units": "seconds",
            "deadlines_s": [float(d) for d in deadlines_s],
            "queue_validation_status": "PENDING_T9",
            "uncertainty_validation_status": "PENDING_T10",
            "scientific_acceptance": False,
        },
        s0_identity=(
            dict(s0_identity)
            if s0_identity is not None
            else {
                "status": "PENDING_T9",
                "model_sha256": None,
                "training_inventory_sha256": None,
            }
        ),
        crps_policy=crps_policy,
    )


def make_t8_freeze_fixture(
    *,
    families: Sequence[str] = ("token_linear", "lognormal", "gamma", "weibull"),
    online: bool = True,
    deadlines_s: Sequence[float] = (0.5, 1.0, 2.0),
    crps_policy: CrpsPolicy = _DEFAULT_CRPS_POLICY,
) -> tuple[ModelManifest, str]:
    """Fit genuine synthetic models and return (frozen_manifest, independent_expected_sha256)."""
    train, selection, length_model = make_t8_selection_fixture()
    contract = AnalysisContract()
    sel_report = select_service_family(
        train,
        selection,
        families=families,
        contract=contract,
        length_model=length_model if online else None,
        crps_policy=crps_policy,
    )
    ctx = make_t8_freeze_context(
        train,
        selection,
        service_contract=contract,
        length_contract=contract,
        deadlines_s=deadlines_s,
        crps_policy=crps_policy,
    )
    manifest = freeze_models(
        {"length": length_model, "service": sel_report.winning_model},
        sel_report,
        freeze_context=ctx,
    )
    independent_anchor = str(manifest.manifest_sha256)
    return manifest, independent_anchor


@contextmanager
def injected_score_failure(monkeypatch: object, *, family: str) -> Iterator[dict[str, int]]:
    """Inject a CrpsNumericalError at the scoring boundary for a specific fitted family."""
    import analysis.main.service_model as sm

    orig_fn = sm._score_fitted_family_on_selection
    state = {"calls": 0}

    def _wrapped(
        model: ServiceModel,
        by_run: Mapping[str, Sequence[Mapping[str, object]]],
        *,
        length_model: LengthModel | None,
        policy: CrpsPolicy,
        **kwargs: object,
    ) -> tuple[dict[str, float], float, dict[str, object]]:
        if model.family == family:
            state["calls"] += 1
            raise CrpsNumericalError(f"injected numerical scorer failure for family={family}")
        return orig_fn(model, by_run, length_model=length_model, policy=policy, **kwargs)

    monkeypatch.setattr(sm, "_score_fitted_family_on_selection", _wrapped)  # type: ignore[attr-defined]
    yield state
    assert state["calls"] >= 1, f"expected scoring boundary for family={family!r} to be reached"


def fraction_empirical_crps_double_sum(
    support: Sequence[Fraction | float | str],
    probabilities: Sequence[Fraction | float | str],
    y_obs: Fraction | float | str,
) -> Fraction:
    """Exact Fraction double-sum CRPS oracle: sum_i p_i |x_i - y| - 0.5 sum_ij p_i p_j |x_i - x_j|."""
    x_fracs = [Fraction(x) for x in support]
    p_fracs = [Fraction(p) for p in probabilities]
    y_frac = Fraction(y_obs)
    assert sum(p_fracs) == Fraction(1, 1)

    term1 = sum((p_i * abs(x_i - y_frac) for x_i, p_i in zip(x_fracs, p_fracs, strict=True)), Fraction(0, 1))
    double_sum = Fraction(0, 1)
    for x_i, p_i in zip(x_fracs, p_fracs, strict=True):
        for x_j, p_j in zip(x_fracs, p_fracs, strict=True):
            double_sum += p_i * p_j * abs(x_i - x_j)
    return term1 - Fraction(1, 2) * double_sum


# 8-point Gauss-Legendre nodes and weights on [-1, 1] for independent reference integration
_GL8_NODES: tuple[float, ...] = (
    -0.9602898564975362316835608686,
    -0.7966664774136267395915539365,
    -0.5255324099163289858177390492,
    -0.1834346424956498049394761424,
    0.1834346424956498049394761424,
    0.5255324099163289858177390492,
    0.7966664774136267395915539365,
    0.9602898564975362316835608686,
)
_GL8_WEIGHTS: tuple[float, ...] = (
    0.1012285362903762591525313543,
    0.2223810344533744705443559944,
    0.3137066458778872873379622020,
    0.3626837833783619829651504493,
    0.3626837833783619829651504493,
    0.3137066458778872873379622020,
    0.2223810344533744705443559944,
    0.1012285362903762591525313543,
)


def _gl8_composite(fn: Callable[[float], float], a: float, b: float, n_panels: int) -> float:
    if b <= a:
        return 0.0
    h = (b - a) / n_panels
    total = 0.0
    for idx in range(n_panels):
        x0 = a + idx * h
        x1 = x0 + h
        mid = 0.5 * (x0 + x1)
        half = 0.5 * h
        sub = 0.0
        for node, weight in zip(_GL8_NODES, _GL8_WEIGHTS, strict=True):
            sub += weight * fn(mid + half * node)
        total += half * sub
    return total


def independent_gauss_legendre_crps_oracle(
    cdf_fn: Callable[[float], float],
    sf_fn: Callable[[float], float],
    y_obs: float,
    upper_s: float,
    *,
    panels: int = 256,
) -> tuple[float, float]:
    """Independent composite 8-point Gauss-Legendre CRPS oracle with doubled-resolution convergence check."""
    assert upper_s >= y_obs >= 0.0

    def _left_integrand(s: float) -> float:
        v = cdf_fn(s)
        return v * v

    def _right_integrand(s: float) -> float:
        v = sf_fn(s)
        return v * v

    right_edges: list[float] = [y_obs]
    cur = max(y_obs, 1e-4)
    if cur > y_obs and cur < upper_s:
        right_edges.append(cur)
    while cur * 2.0 < upper_s:
        cur *= 2.0
        right_edges.append(cur)
    if right_edges[-1] < upper_s:
        right_edges.append(upper_s)

    sub_panels = max(16, panels // max(1, len(right_edges) - 1))
    coarse = _gl8_composite(_left_integrand, 0.0, y_obs, panels) + sum(
        _gl8_composite(_right_integrand, right_edges[i], right_edges[i + 1], sub_panels)
        for i in range(len(right_edges) - 1)
    )
    fine = _gl8_composite(_left_integrand, 0.0, y_obs, panels * 2) + sum(
        _gl8_composite(_right_integrand, right_edges[i], right_edges[i + 1], sub_panels * 2)
        for i in range(len(right_edges) - 1)
    )
    return fine, abs(fine - coarse)


def independent_exponential_mixture_energy_oracle(
    scales: Sequence[float],
    weights: Sequence[float],
    y_obs: float,
) -> float:
    """Analytical energy-representation CRPS oracle for mixtures of Exponential(scale=theta_i) (§5)."""
    w_sum = sum(weights)
    w_norm = [w / w_sum for w in weights]
    term1 = 0.0
    for theta, w in zip(scales, w_norm, strict=True):
        # E|X - y| for X ~ Exp(scale=theta) is y + theta * (2 * exp(-y / theta) - 1)
        e_abs_y = y_obs + theta * (2.0 * math.exp(-y_obs / theta) - 1.0)
        term1 += w * e_abs_y
    term2 = 0.0
    for theta_i, w_i in zip(scales, w_norm, strict=True):
        for theta_j, w_j in zip(scales, w_norm, strict=True):
            e_abs_ij = theta_i + theta_j - (2.0 * theta_i * theta_j) / (theta_i + theta_j)
            term2 += w_i * w_j * e_abs_ij
    return term1 - 0.5 * term2


def independent_lognormal_mixture_energy_oracle(
    params: Sequence[tuple[float, float]],
    weights: Sequence[float],
    y_obs: float,
) -> float:
    """Analytical energy-representation CRPS oracle for mixtures of Lognormal(mu_i, sigma_i) (§5)."""
    sqrt2 = math.sqrt(2.0)

    def _phi(z: float) -> float:
        return 0.5 * math.erfc(-z / sqrt2)

    w_sum = sum(weights)
    w_norm = [w / w_sum for w in weights]
    term1 = 0.0
    for (mu, sigma), w in zip(params, w_norm, strict=True):
        m = math.exp(mu + 0.5 * sigma * sigma)
        if y_obs <= 0.0:
            e_abs_y = m
        else:
            z = (math.log(y_obs) - mu) / sigma
            e_abs_y = y_obs * (2.0 * _phi(z) - 1.0) + 2.0 * m * (1.0 - _phi(z - sigma)) - m
        term1 += w * e_abs_y

    term2 = 0.0
    for (mu_i, sig_i), w_i in zip(params, w_norm, strict=True):
        m_i = math.exp(mu_i + 0.5 * sig_i * sig_i)
        for (mu_j, sig_j), w_j in zip(params, w_norm, strict=True):
            m_j = math.exp(mu_j + 0.5 * sig_j * sig_j)
            denom = math.hypot(sig_i, sig_j)
            if denom == 0.0:
                e_abs_ij = abs(m_i - m_j)
            else:
                d_i = (mu_i - mu_j + sig_i * sig_i) / denom
                d_j = (mu_j - mu_i + sig_j * sig_j) / denom
                e_abs_ij = m_i * (2.0 * _phi(d_i) - 1.0) + m_j * (2.0 * _phi(d_j) - 1.0)
            term2 += w_i * w_j * e_abs_ij
    return term1 - 0.5 * term2


def independent_equal_shape_weibull_mixture_energy_oracle(
    shape_k: float,
    scales: Sequence[float],
    weights: Sequence[float],
    y_obs: float,
) -> float:
    """Analytical energy-representation CRPS oracle for equal-shape Weibull(k, lambda_i) mixtures (§5)."""
    from analysis.main.probability_scores import regularized_gamma_pq

    inv_k = 1.0 / shape_k
    g_val = math.exp(math.lgamma(1.0 + inv_k))
    w_sum = sum(weights)
    w_norm = [w / w_sum for w in weights]

    term1 = 0.0
    for lam, w in zip(scales, w_norm, strict=True):
        m_i = lam * g_val
        if y_obs <= 0.0:
            e_abs_y = m_i
        else:
            z = (y_obs / lam) ** shape_k
            p_inc, _ = regularized_gamma_pq(1.0 + inv_k, z)
            # E|X - y| = y*(2*F(y) - 1) + E[X] - 2*E[X * 1{X <= y}]
            e_abs_y = y_obs * (-2.0 * math.expm1(-z) - 1.0) + m_i * (1.0 - 2.0 * p_inc)
        term1 += w * e_abs_y

    term2 = 0.0
    for lam_i, w_i in zip(scales, w_norm, strict=True):
        m_i = lam_i * g_val
        for lam_j, w_j in zip(scales, w_norm, strict=True):
            m_j = lam_j * g_val
            rate_sum = (lam_i ** (-shape_k)) + (lam_j ** (-shape_k))
            e_min = g_val * (rate_sum ** (-inv_k))
            e_abs_ij = m_i + m_j - 2.0 * e_min
            term2 += w_i * w_j * e_abs_ij
    return term1 - 0.5 * term2
