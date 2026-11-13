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


@dataclass(frozen=True, slots=True)
class AnalysisContract:
    schema_version: str = "paper1-analysis-contract-v1"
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
) -> list[float]:
    """Hazard features at step n >= 1 (Gap 1, Option 1-A): the cap M is not a feature.

    With greedy decoding the engine never sees ``max_tokens``, so the latent length N* cannot
    depend on it; M enters the model only as the truncation point in :func:`pmf`
    (decision record 2026-11-09 §1.2).
    """
    canon = normalize_task_class(task_class)
    feats = [
        math.log1p(max(1, step_n)),
        math.log1p(max(1, input_tokens)),
        math.log(max(1, c_adm)),
    ]
    for tc in task_classes:
        feats.append(1.0 if canon == normalize_task_class(tc) else 0.0)
    return feats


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
        c_adm = int(row["c_adm"])
        task_class = str(row.get("task_class", cfg.task_classes[0]))
        last_step = obs_n if obs_n < cap_m else cap_m - 1
        for step_n in range(1, last_step + 1):
            hazard_X.append(
                _raw_hazard_features(step_n, lin, c_adm, task_class, cfg.task_classes)
            )
            hazard_y.append(1.0 if (obs_n < cap_m and step_n == obs_n) else 0.0)

    dim_non_intercept = 3 + len(cfg.task_classes)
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
    c_adm = int(z["c_adm"])
    task_class = str(x.get("task_class", model.task_classes[0]))
    probs = [0.0] * (M + 1)
    survival = 1.0
    for step_n in range(1, M):
        raw = _raw_hazard_features(step_n, lin, c_adm, task_class, model.task_classes)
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
