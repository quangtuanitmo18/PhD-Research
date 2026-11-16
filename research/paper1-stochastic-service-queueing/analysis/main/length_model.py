from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence


class FinalSplitLeakageError(RuntimeError):
    """Raised if FINAL split data is accessed during training or model selection."""


class SplitIsolationError(RuntimeError):
    """Raised when a row's split label is missing or differs from the split an API requires.

    Fitting APIs accept only explicitly labelled TRAIN rows and selection APIs only explicitly
    labelled SELECTION rows; a missing label is never defaulted to TRAIN or SELECTION.
    """


def require_split(rows: Sequence[Mapping[str, Any]], expected: str, *, caller: str) -> None:
    """Fail closed unless every row carries the explicit split label ``expected``.

    FINAL rows always raise ``FinalSplitLeakageError``; any other mismatch, including a missing
    label, raises ``SplitIsolationError``.
    """
    for idx, row in enumerate(rows):
        raw = row.get("split")
        label = raw.strip().upper() if isinstance(raw, str) else None
        if label == "FINAL":
            raise FinalSplitLeakageError(f"{caller} forbidden from reading FINAL split")
        if label != expected:
            raise SplitIsolationError(
                f"{caller} accepts only split={expected!r} rows; row {idx} has split={raw!r}"
            )


_TASK_CLASS_ALIASES = {
    "short_qa": "SYNTHETIC_RETRIEVAL",
    "summarization": "BOUNDED_SUMMARIZATION",
    "continuation": "TEXT_CONTINUATION",
}


def normalize_task_class(task_class: str) -> str:
    return _TASK_CLASS_ALIASES.get(task_class, task_class)


ANALYSIS_CONTRACT_V1 = "paper1-analysis-contract-v1"
# v4 feature sets (DR-3 R3.5-R3.7, DR-2 R4.3-R4.4): hazard on [ln(1+n), ln(1+L)], service kernel
# without task-class indicators, optional ln rho_nom column. A v2 contract has no task classes.
ANALYSIS_CONTRACT_V2 = "paper1-analysis-contract-v2"
ANALYSIS_CONTRACT_VERSIONS: frozenset[str] = frozenset({ANALYSIS_CONTRACT_V1, ANALYSIS_CONTRACT_V2})


@dataclass(frozen=True, slots=True)
class AnalysisContract:
    schema_version: str = ANALYSIS_CONTRACT_V1
    l2_penalty: float = 1e-3
    max_iter: int = 80
    learning_rate: float = 0.15
    tol: float = 1e-6
    task_classes: tuple[str, ...] = (
        "SYNTHETIC_RETRIEVAL",
        "BOUNDED_SUMMARIZATION",
        "TEXT_CONTINUATION",
    )
    min_dispersion: float = 1e-3
    max_dispersion: float = 10.0


def v4_contract() -> AnalysisContract:
    """The analysis contract of the v4 design: schema v2, no task classes."""
    return AnalysisContract(schema_version=ANALYSIS_CONTRACT_V2, task_classes=())


def contract_is_v4(contract: AnalysisContract) -> bool:
    """True for a v2 contract; a v2 contract that lists task classes is refused."""
    if contract.schema_version != ANALYSIS_CONTRACT_V2:
        return False
    if contract.task_classes:
        raise ValueError(
            f"{ANALYSIS_CONTRACT_V2} has no task-class features; got task_classes="
            f"{contract.task_classes!r}"
        )
    return True


def require_v4_contract(contract: AnalysisContract, *, caller: str) -> None:
    """Refuse a model or policy built under the v3 feature sets (contract schema v1)."""
    if not contract_is_v4(contract):
        raise ValueError(
            f"{caller} requires an analysis contract {ANALYSIS_CONTRACT_V2!r} (v4 feature sets); "
            f"got {contract.schema_version!r}. Models frozen under the v3 feature sets cannot be "
            "used for v4 reports; refit on TRAIN with v4_contract()."
        )


def default_task_class(task_classes: Sequence[str]) -> str:
    """Fallback task-class label for rows without one; empty under a v2 contract."""
    return task_classes[0] if task_classes else ""


@dataclass(frozen=True, slots=True)
class LengthModel:
    weights: tuple[float, ...]
    feature_means: tuple[float, ...]
    feature_stds: tuple[float, ...]
    task_classes: tuple[str, ...]
    converged: bool
    iterations: int
    contract: AnalysisContract


def mixture_cdf(
    s: float,
    oracle: Callable[[float, int], float],
    pmf_dist: Mapping[int, float] | Sequence[float],
    *,
    max_tokens: int | None = None,
) -> float:
    """Marginalize an oracle conditional CDF over a discrete output-length PMF."""
    if not math.isfinite(s):
        raise ValueError("s must be finite")
    items: list[tuple[int, float]]
    if isinstance(pmf_dist, dict) or hasattr(pmf_dist, "items"):
        items = [(int(k), float(v)) for k, v in pmf_dist.items()]  # type: ignore[union-attr]
    else:
        items = [(idx, float(v)) for idx, v in enumerate(pmf_dist)]
    if not items:
        raise ValueError("pmf_dist must not be empty")

    total_mass = 0.0
    for length_n, prob in items:
        if not math.isfinite(prob):
            raise ValueError("pmf contains non-finite mass")
        if prob < 0.0:
            raise ValueError("pmf contains negative mass")
        if length_n < 0 or (max_tokens is not None and length_n > max_tokens):
            raise ValueError(f"length {length_n} is outside valid bounds 0..{max_tokens}")
        total_mass += prob

    if abs(total_mass - 1.0) > 1e-6:
        raise ValueError(f"pmf is not normalized (sum={total_mass})")

    acc = 0.0
    for length_n, prob in items:
        if prob > 0.0:
            cdf_val = float(oracle(s, length_n))
            if not math.isfinite(cdf_val) or cdf_val < -1e-9 or cdf_val > 1.0 + 1e-9:
                raise ValueError(f"oracle returned invalid CDF value {cdf_val}")
            acc += prob * min(1.0, max(0.0, cdf_val))
    return min(1.0, max(0.0, acc))


def _sigmoid(z: float) -> float:
    if z >= 0.0:
        ez = math.exp(-min(z, 60.0))
        return 1.0 / (1.0 + ez)
    ez = math.exp(max(z, -60.0))
    return ez / (1.0 + ez)


def _raw_hazard_features(
    step_n: int,
    input_tokens: int,
    c_adm: int,
    task_class: str,
    task_classes: tuple[str, ...],
    *,
    v4: bool = False,
) -> list[float]:
    """Hazard features at step n >= 1 (Gap 1, Option 1-A): the cap M is not a feature.

    With greedy decoding the engine never sees ``max_tokens``, so the latent length N* cannot
    depend on it; M enters the model only as the truncation point in :func:`pmf`
    (decision record 2026-11-09 §1.2). Under a v2 contract (``v4=True``, DR-3 R3.5-R3.6) the
    features are [ln(1+n), ln(1+L)] only: no ln C_adm and no task-class indicators.
    """
    if v4:
        return [math.log1p(max(1, step_n)), math.log1p(max(1, input_tokens))]
    canon = normalize_task_class(task_class)
    feats = [
        math.log1p(max(1, step_n)),
        math.log1p(max(1, input_tokens)),
        math.log(max(1, c_adm)),
    ]
    for tc in task_classes:
        feats.append(1.0 if canon == normalize_task_class(tc) else 0.0)
    return feats


def hazard_feature_count(contract: AnalysisContract) -> int:
    """Number of non-intercept hazard features under ``contract``."""
    return 2 if contract_is_v4(contract) else 3 + len(contract.task_classes)


def fit_length(
    train: Sequence[Mapping[str, Any]],
    contract: AnalysisContract | None = None,
) -> LengthModel:
    """Fit the capped discrete-time logistic hazard model on TRAIN records (Gap 1, Option 1-A).

    Completed-request support is N in {1, ..., M} with hazard ``h_n = P(N* = n | N* >= n, X, Z)``
    indexed by step ``n >= 1``. A ``NATURAL_EOS`` row with ``1 <= N < M`` contributes steps
    ``1..N`` (``y = 1`` at ``N``); a row with ``N = M`` contributes steps ``1..M-1`` with ``y = 0``.
    Step ``M`` is never in the likelihood. Rows with ``N = 0`` or ``N > M`` are contract
    violations and are rejected, not dropped (decision record 2026-11-09 §1.1).
    """
    cfg = contract or AnalysisContract()
    if not train:
        raise ValueError("train records must not be empty")
    require_split(train, "TRAIN", caller="fit_length")
    is_v4 = contract_is_v4(cfg)

    hazard_X: list[list[float]] = []
    hazard_y: list[float] = []
    for row in train:
        mode = str(row.get("generation_mode", "NATURAL_EOS"))
        if mode == "FIXED_LENGTH":
            continue
        lin = int(row["input_tokens"])
        cap_m = int(row["output_max_tokens"])
        obs_n = int(row["output_tokens"])
        if cap_m < 1 or obs_n < 1 or obs_n > cap_m:
            raise ValueError(
                "fit_length: completed NATURAL_EOS TRAIN row must satisfy 1 <= output_tokens <= "
                f"output_max_tokens, got output_tokens={obs_n}, output_max_tokens={cap_m} "
                f"(request_id={row.get('request_id')!r})"
            )
        c_adm = 1 if is_v4 else int(row["c_adm"])
        task_class = str(row.get("task_class", default_task_class(cfg.task_classes)))
        last_step = obs_n if obs_n < cap_m else cap_m - 1
        for step_n in range(1, last_step + 1):
            hazard_X.append(
                _raw_hazard_features(step_n, lin, c_adm, task_class, cfg.task_classes, v4=is_v4)
            )
            hazard_y.append(1.0 if (obs_n < cap_m and step_n == obs_n) else 0.0)

    dim_non_intercept = hazard_feature_count(cfg)
    if not hazard_X:
        return LengthModel(
            weights=(0.0,) * (1 + dim_non_intercept),
            feature_means=(0.0,) * dim_non_intercept,
            feature_stds=(1.0,) * dim_non_intercept,
            task_classes=cfg.task_classes,
            converged=True,
            iterations=0,
            contract=cfg,
        )

    n_rows = len(hazard_X)
    means: list[float] = []
    stds: list[float] = []
    for j in range(dim_non_intercept):
        col_mean = sum(r[j] for r in hazard_X) / n_rows
        col_var = sum((r[j] - col_mean) ** 2 for r in hazard_X) / n_rows
        col_std = math.sqrt(col_var) if col_var > 1e-12 else 1.0
        means.append(col_mean)
        stds.append(col_std)

    design: list[list[float]] = []
    for r in hazard_X:
        design.append([1.0, *[(r[j] - means[j]) / stds[j] for j in range(dim_non_intercept)]])

    weights, converged, iters = _newton_logistic(design, hazard_y, cfg)

    return LengthModel(
        weights=tuple(weights),
        feature_means=tuple(means),
        feature_stds=tuple(stds),
        task_classes=cfg.task_classes,
        converged=converged,
        iterations=iters,
        contract=cfg,
    )


def _solve_spd(a_mat: list[list[float]], b_vec: list[float]) -> list[float] | None:
    """Gaussian elimination with partial pivoting; None if the system is singular."""
    n = len(b_vec)
    aug = [list(map(float, row)) + [float(b)] for row, b in zip(a_mat, b_vec, strict=True)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(aug[r][col]))
        if abs(aug[piv][col]) < 1e-14:
            return None
        aug[col], aug[piv] = aug[piv], aug[col]
        for r in range(col + 1, n):
            f = aug[r][col] / aug[col][col]
            if f:
                for k in range(col, n + 1):
                    aug[r][k] -= f * aug[col][k]
    out = [0.0] * n
    for r in range(n - 1, -1, -1):
        out[r] = (aug[r][n] - sum(aug[r][k] * out[k] for k in range(r + 1, n))) / aug[r][r]
    return out


def _penalised_logloss(
    design: Sequence[Sequence[float]], y: Sequence[float], w: Sequence[float], l2: float
) -> float:
    total = 0.0
    for row, y_val in zip(design, y, strict=True):
        z = sum(a * b for a, b in zip(w, row, strict=True))
        # log(1 + exp(z)) - y z, computed stably
        total += (max(z, 0.0) + math.log1p(math.exp(-abs(z)))) - y_val * z
    return total / len(y) + 0.5 * l2 * sum(v * v for v in w[1:])


def _newton_logistic(
    design: Sequence[Sequence[float]], y: Sequence[float], cfg: AnalysisContract
) -> tuple[list[float], bool, int]:
    """Penalised logistic MLE by Newton-Raphson (IRLS) with step halving (decision record D-R1).

    Objective: mean log-loss + (l2/2) * ||w_non-intercept||^2, the criterion the earlier gradient
    descent minimised. Starts from the empirical log-odds of the hazard; columns that are zero in
    every row keep weight 0 (unidentified); exact collinearity is resolved by a 1e-9 ridge
    (minimum-norm, predictions unchanged). Converged when the largest accepted step is below
    ``cfg.tol`` within ``cfg.max_iter`` Newton iterations.
    """
    dim = len(design[0])
    n = len(y)
    l2 = float(cfg.l2_penalty)
    active = [j for j in range(dim) if j == 0 or any(row[j] != 0.0 for row in design)]
    rate = min(max(sum(y) / n, 1e-12), 1.0 - 1e-12)
    w = [0.0] * dim
    w[0] = math.log(rate / (1.0 - rate))
    obj = _penalised_logloss(design, y, w, l2)
    for it in range(1, cfg.max_iter + 1):
        k = len(active)
        grad = [0.0] * k
        hess = [[0.0] * k for _ in range(k)]
        for row, y_val in zip(design, y, strict=True):
            z = sum(a * b for a, b in zip(w, row, strict=True))
            p = _sigmoid(z)
            diff = p - y_val
            wt = p * (1.0 - p)
            xa = [row[j] for j in active]
            for a in range(k):
                grad[a] += diff * xa[a]
                if wt:
                    ha = hess[a]
                    xw = wt * xa[a]
                    for b in range(a, k):
                        ha[b] += xw * xa[b]
        for a in range(k):
            grad[a] /= n
            for b in range(a, k):
                hess[a][b] /= n
                hess[b][a] = hess[a][b]
            if active[a] != 0:
                grad[a] += l2 * w[active[a]]
                hess[a][a] += l2
        step = _solve_spd(hess, grad)
        if step is None:
            # Exactly collinear columns (e.g. standardised task-class dummies that sum to zero) have
            # a null direction that leaves every linear predictor unchanged; a 1e-9 ridge picks the
            # minimum-norm solution along it.
            ridged = [[h + (1e-9 if (a == b and active[a] != 0) else 0.0) for b, h in enumerate(row)]
                      for a, row in enumerate(hess)]
            step = _solve_spd(ridged, grad)
            if step is None:
                return w, False, it
        scale = 1.0
        while True:
            cand = list(w)
            for a, j in enumerate(active):
                cand[j] = w[j] - scale * step[a]
            cand_obj = _penalised_logloss(design, y, cand, l2)
            if cand_obj <= obj + 1e-15:
                break
            if scale < 1e-8:
                # no decrease along the Newton direction: not a verified optimum
                return w, False, it
            scale *= 0.5
        max_step = max(abs(cand[j] - w[j]) for j in active)
        w, obj = cand, cand_obj
        if max_step < cfg.tol:
            return w, True, it
    return w, False, cfg.max_iter


def pmf(
    model: LengthModel,
    x: Mapping[str, Any],
    z: Mapping[str, Any],
    M: int,
) -> list[float]:
    """Compute the output-length PMF over 0..M at (x, z); index 0 is always 0 (Gap 1, Option 1-A).

    ``P(N = n) = h_n * prod_{k < n} (1 - h_k)`` for ``1 <= n <= M - 1`` and
    ``P(N = M) = prod_{k=1}^{M-1} (1 - h_k)``. This sums to 1 by construction; no post-hoc
    renormalisation is applied. ``M = 1`` is a point mass at ``N = 1``.
    """
    if M < 1:
        raise ValueError("M must be at least 1")
    mode = str(x.get("generation_mode", "NATURAL_EOS"))
    if mode == "FIXED_LENGTH":
        return [0.0] * M + [1.0]

    lin = int(x["input_tokens"])
    is_v4 = contract_is_v4(model.contract)
    # v4 (DR-3 R3.5): the length law does not depend on the admission state; z is not read.
    c_adm = 1 if is_v4 else int(z["c_adm"])
    task_class = str(x.get("task_class", default_task_class(model.task_classes)))
    probs = [0.0] * (M + 1)
    survival = 1.0
    for step_n in range(1, M):
        raw = _raw_hazard_features(
            step_n, lin, c_adm, task_class, model.task_classes, v4=is_v4
        )
        normed = [
            1.0,
            *[
                (raw[j] - model.feature_means[j]) / model.feature_stds[j]
                for j in range(len(raw))
            ],
        ]
        logit = sum(w * f for w, f in zip(model.weights, normed, strict=True))
        hazard = _sigmoid(logit)
        probs[step_n] = survival * hazard
        survival *= 1.0 - hazard
    probs[M] = max(0.0, survival)
    return probs


# ---------------------------------------------------------------------------------------------
# v4 S5 side check (DR-3 R3.7): does the hazard depend on the cap M or on C_adm?
# Reported only; never used by ``freeze_models``.
# ---------------------------------------------------------------------------------------------

AUGMENTED_HAZARD_FEATURES: tuple[str, ...] = (
    "log1p_step_n",
    "log1p_input_tokens",
    "log1p_output_max_tokens",
    "log_c_adm",
)
_WALD_Z_975 = 1.959963984540054


@dataclass(frozen=True, slots=True)
class AugmentedHazardFit:
    """Hazard with ln(1+M) and ln C_adm added to the v4 features, fitted on TRAIN (R3.7)."""

    feature_names: tuple[str, ...]
    weights: tuple[float, ...]  # intercept first, standardised scale
    feature_means: tuple[float, ...]
    feature_stds: tuple[float, ...]
    coefficients: dict[str, float]  # per unit of the raw feature
    standard_errors: dict[str, float | None]
    wald_ci95: dict[str, tuple[float, float] | None]
    n_hazard_rows: int
    converged: bool
    iterations: int


def _augmented_features(step_n: int, input_tokens: int, cap_m: int, c_adm: int) -> list[float]:
    return [
        math.log1p(max(1, step_n)),
        math.log1p(max(1, input_tokens)),
        math.log1p(max(1, cap_m)),
        math.log(max(1, c_adm)),
    ]


def _hazard_rows(
    rows: Sequence[Mapping[str, Any]], *, caller: str
) -> tuple[list[tuple[int, int, int, int]], list[list[float]], list[float]]:
    marks: list[tuple[int, int, int, int]] = []
    feats: list[list[float]] = []
    ys: list[float] = []
    for row in rows:
        if str(row.get("generation_mode", "NATURAL_EOS")) == "FIXED_LENGTH":
            continue
        lin = int(row["input_tokens"])
        cap_m = int(row["output_max_tokens"])
        obs_n = int(row["output_tokens"])
        if cap_m < 1 or obs_n < 1 or obs_n > cap_m:
            raise ValueError(
                f"{caller}: completed NATURAL_EOS row must satisfy 1 <= output_tokens <= "
                f"output_max_tokens, got output_tokens={obs_n}, output_max_tokens={cap_m}"
            )
        c_adm = int(row["c_adm"])
        marks.append((lin, cap_m, obs_n, c_adm))
        last_step = obs_n if obs_n < cap_m else cap_m - 1
        for step_n in range(1, last_step + 1):
            feats.append(_augmented_features(step_n, lin, cap_m, c_adm))
            ys.append(1.0 if (obs_n < cap_m and step_n == obs_n) else 0.0)
    return marks, feats, ys


def fit_length_augmented(
    train: Sequence[Mapping[str, Any]],
    contract: AnalysisContract | None = None,
) -> AugmentedHazardFit:
    """Fit the augmented hazard on TRAIN with the same estimator as :func:`fit_length`.

    Coefficients and Wald 95 % intervals are per unit of the raw feature. The standard errors
    come from the inverse of the penalised observed information at the optimum; a feature that
    is constant on TRAIN (for example a single cap M) is unidentified and reports ``None``.
    """
    cfg = contract or v4_contract()
    if not train:
        raise ValueError("train records must not be empty")
    require_split(train, "TRAIN", caller="fit_length_augmented")
    _, feats, ys = _hazard_rows(train, caller="fit_length_augmented")
    if not feats:
        raise ValueError("fit_length_augmented: no NATURAL_EOS hazard rows in TRAIN")
    dim = len(AUGMENTED_HAZARD_FEATURES)
    n_rows = len(feats)
    means: list[float] = []
    stds: list[float] = []
    constant: list[bool] = []
    for j in range(dim):
        col_mean = math.fsum(r[j] for r in feats) / n_rows
        col_var = math.fsum((r[j] - col_mean) ** 2 for r in feats) / n_rows
        is_const = col_var <= 1e-12
        means.append(col_mean)
        stds.append(1.0 if is_const else math.sqrt(col_var))
        constant.append(is_const)
    design = [[1.0, *[(r[j] - means[j]) / stds[j] for j in range(dim)]] for r in feats]
    weights, converged, iters = _newton_logistic(design, ys, cfg)

    active = [0, *[j + 1 for j in range(dim) if not constant[j]]]
    info = [[0.0] * len(active) for _ in active]
    for row in design:
        p = _sigmoid(sum(a * b for a, b in zip(weights, row, strict=True)))
        wt = p * (1.0 - p)
        xa = [row[j] for j in active]
        for a in range(len(active)):
            for b in range(a, len(active)):
                info[a][b] += wt * xa[a] * xa[b]
    for a in range(len(active)):
        for b in range(a):
            info[a][b] = info[b][a]
        if active[a] != 0:
            info[a][a] += n_rows * float(cfg.l2_penalty)
    variances: dict[int, float | None] = {}
    for a, j in enumerate(active):
        unit = [1.0 if b == a else 0.0 for b in range(len(active))]
        col = _solve_spd([list(r) for r in info], unit)
        variances[j] = None if col is None or col[a] <= 0.0 else col[a]

    coefficients: dict[str, float] = {}
    errors: dict[str, float | None] = {}
    intervals: dict[str, tuple[float, float] | None] = {}
    for j, name in enumerate(AUGMENTED_HAZARD_FEATURES):
        coef = weights[j + 1] / stds[j]
        coefficients[name] = coef
        var = variances.get(j + 1)
        if constant[j] or var is None:
            errors[name] = None
            intervals[name] = None
            continue
        se = math.sqrt(var) / stds[j]
        errors[name] = se
        intervals[name] = (coef - _WALD_Z_975 * se, coef + _WALD_Z_975 * se)
    return AugmentedHazardFit(
        feature_names=AUGMENTED_HAZARD_FEATURES,
        weights=tuple(weights),
        feature_means=tuple(means),
        feature_stds=tuple(stds),
        coefficients=coefficients,
        standard_errors=errors,
        wald_ci95=intervals,
        n_hazard_rows=n_rows,
        converged=converged,
        iterations=iters,
    )


def _augmented_log_prob(fit: AugmentedHazardFit, lin: int, cap_m: int, obs_n: int, c_adm: int) -> float:
    log_p = 0.0
    last_step = obs_n if obs_n < cap_m else cap_m - 1
    for step_n in range(1, last_step + 1):
        raw = _augmented_features(step_n, lin, cap_m, c_adm)
        normed = [1.0, *[(raw[j] - fit.feature_means[j]) / fit.feature_stds[j] for j in range(len(raw))]]
        hazard = _sigmoid(sum(w * f for w, f in zip(fit.weights, normed, strict=True)))
        is_stop = obs_n < cap_m and step_n == obs_n
        log_p += math.log(max(hazard if is_stop else 1.0 - hazard, 1e-300))
    return log_p


def score_hazard_on_selection(
    base_model: LengthModel,
    augmented: AugmentedHazardFit,
    selection: Sequence[Mapping[str, Any]],
) -> dict[str, object]:
    """Compare the augmented hazard with the frozen-candidate hazard on SELECTION (R3.7).

    Returns the coefficients and Wald intervals of ``augmented`` and the per-row log-score
    difference ln p_aug(N) - ln p_base(N) (positive favours the augmented hazard), with its mean
    per run and the mean over runs. Descriptive: the v4 hazard stays [ln(1+n), ln(1+L)].
    """
    if not selection:
        raise ValueError("selection records must not be empty")
    require_split(selection, "SELECTION", caller="score_hazard_on_selection")
    require_v4_contract(base_model.contract, caller="score_hazard_on_selection")
    per_run: dict[str, list[float]] = {}
    cache: dict[tuple[int, int, int, int], float] = {}
    for row in selection:
        if str(row.get("generation_mode", "NATURAL_EOS")) == "FIXED_LENGTH":
            continue
        lin = int(row["input_tokens"])
        cap_m = int(row["output_max_tokens"])
        obs_n = int(row["output_tokens"])
        if cap_m < 1 or obs_n < 1 or obs_n > cap_m:
            raise ValueError(
                "score_hazard_on_selection: row must satisfy 1 <= output_tokens <= output_max_tokens"
            )
        c_adm = int(row["c_adm"])
        key = (lin, cap_m, obs_n, c_adm)
        diff = cache.get(key)
        if diff is None:
            base_p = pmf(base_model, {"input_tokens": lin}, {}, cap_m)[obs_n]
            diff = _augmented_log_prob(augmented, lin, cap_m, obs_n, c_adm) - math.log(
                max(base_p, 1e-300)
            )
            cache[key] = diff
        per_run.setdefault(str(row.get("run_id", "default")), []).append(diff)
    if not per_run:
        raise ValueError("score_hazard_on_selection: no NATURAL_EOS rows in SELECTION")
    run_means = {run: math.fsum(v) / len(v) for run, v in sorted(per_run.items())}
    return {
        "schema_version": "paper1-hazard-side-check-v1",
        "used_for_freeze": False,
        "feature_names": list(augmented.feature_names),
        "coefficients": dict(augmented.coefficients),
        "standard_errors": dict(augmented.standard_errors),
        "wald_ci95": {k: (None if v is None else list(v)) for k, v in augmented.wald_ci95.items()},
        "n_rows_by_run": {run: len(v) for run, v in sorted(per_run.items())},
        "mean_log_score_diff_by_run": run_means,
        "mean_log_score_diff": math.fsum(run_means.values()) / len(run_means),
        "per_row_log_score_diff_by_run": {run: list(v) for run, v in sorted(per_run.items())},
    }
