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

    dim = 1 + dim_non_intercept
    weights = [0.0] * dim
    converged = False
    iters = 0
    for it in range(1, cfg.max_iter + 1):
        iters = it
        grad = [0.0] * dim
        for row_vec, y_val in zip(design, hazard_y, strict=True):
            z_val = sum(w * f for w, f in zip(weights, row_vec, strict=True))
            pred = _sigmoid(z_val)
            diff = pred - y_val
            for j in range(dim):
                grad[j] += diff * row_vec[j]
        max_step = 0.0
        for j in range(dim):
            reg = 0.0 if j == 0 else cfg.l2_penalty * weights[j]
            g_j = (grad[j] / n_rows) + reg
            step = cfg.learning_rate * g_j
            weights[j] -= step
            max_step = max(max_step, abs(step))
        if max_step < cfg.tol:
            converged = True
            break

    return LengthModel(
        weights=tuple(weights),
        feature_means=tuple(means),
        feature_stds=tuple(stds),
        task_classes=cfg.task_classes,
        converged=converged,
        iterations=iters,
        contract=cfg,
    )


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
