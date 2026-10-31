"""Pure-stdlib bounded likelihood fitting and analytical proper scores.

All distributions are parameterized by arithmetic mean and one constant shape.
No fitting function accesses source files, block labels, or held-out responses.
"""

import math
from statistics import NormalDist, fmean, median

NORMAL = NormalDist()
FIT_SETTINGS = {
    "beta_bounds": [-8.0, 8.0], "sigma_bounds": [0.001, 2.0],
    "shape_bounds": [0.05, 10000.0], "simplex_step": 0.05,
    "max_iterations": 4000, "parameter_tolerance": 1e-8,
    "objective_tolerance": 1e-10, "gamma_tolerance": 2e-14,
    "gamma_max_iterations": 10000, "quantile_bisections": 90,
}


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def features(row, state):
    return [1., (row["input_tokens"] - 64) / 192] + ([row["C_adm"] - 1.] if state else [])


def least_squares(matrix, target):
    """Normal equations with partial pivoting for fixed tiny, full-rank designs."""
    p = len(matrix[0])
    augmented = [[sum(row[i] * row[j] for row in matrix) for j in range(p)]
                 + [sum(row[i] * y for row, y in zip(matrix, target, strict=True))]
                 for i in range(p)]
    for i in range(p):
        pivot = max(range(i, p), key=lambda j: abs(augmented[j][i]))
        augmented[i], augmented[pivot] = augmented[pivot], augmented[i]
        if abs(augmented[i][i]) < 1e-12:
            raise ValueError("rank-deficient fixed design")
        scale = augmented[i][i]
        augmented[i] = [v / scale for v in augmented[i]]
        for j in range(p):
            if j != i:
                scale = augmented[j][i]
                augmented[j] = [v - scale * w for v, w in
                                zip(augmented[j], augmented[i], strict=True)]
    return [row[-1] for row in augmented]


def minimize(function, initial, bounds, max_iter=4000):
    """One deterministic projected Nelder-Mead run; no favorable restarts."""
    def project(point):
        return [max(lo, min(hi, v)) for v, (lo, hi) in zip(point, bounds, strict=True)]

    def evaluate(point):
        point = project(point)
        try:
            value = function(point)
        except (ValueError, OverflowError, ZeroDivisionError):
            value = math.inf
        return (value if math.isfinite(value) else math.inf, point)

    first = project(initial)
    simplex = [evaluate(first)]
    for j in range(len(first)):
        point = first.copy()
        point[j] += -.05 if point[j] + .05 > bounds[j][1] else .05
        simplex.append(evaluate(point))
    converged = False
    iteration = 0
    for iteration in range(max_iter):
        simplex.sort(key=lambda pair: (pair[0], pair[1]))
        spread_x = max(abs(v - w) for _, point in simplex[1:]
                       for v, w in zip(point, simplex[0][1], strict=True))
        spread_f = max(abs(pair[0] - simplex[0][0]) for pair in simplex[1:])
        if spread_x < 1e-8 and spread_f < 1e-10:
            converged = math.isfinite(simplex[0][0])
            break
        center = [fmean(pair[1][j] for pair in simplex[:-1]) for j in range(len(first))]
        worst = simplex[-1][1]
        reflected = evaluate([2 * c - w for c, w in zip(center, worst, strict=True)])
        if reflected[0] < simplex[0][0]:
            expanded = evaluate([3 * c - 2 * w for c, w in zip(center, worst, strict=True)])
            simplex[-1] = expanded if expanded[0] < reflected[0] else reflected
        elif reflected[0] < simplex[-2][0]:
            simplex[-1] = reflected
        else:
            outside = reflected[0] < simplex[-1][0]
            endpoint = reflected[1] if outside else worst
            contracted = evaluate([(c + e) / 2 for c, e in zip(center, endpoint, strict=True)])
            threshold = reflected[0] if outside else simplex[-1][0]
            if contracted[0] < threshold:
                simplex[-1] = contracted
            else:
                best = simplex[0][1]
                simplex = [simplex[0]] + [evaluate([(v + b) / 2 for v, b in
                           zip(pair[1], best, strict=True)]) for pair in simplex[1:]]
    simplex.sort(key=lambda pair: (pair[0], pair[1]))
    value, point = simplex[0]
    hits = [i for i, (v, (lo, hi)) in enumerate(zip(point, bounds, strict=True))
            if min(v - lo, hi - v) < 1e-7]
    return {"parameters": point, "objective": value, "converged": converged,
            "iterations": iteration + 1 if max_iter else 0, "boundary_hits": hits,
            "method": "single_start_bounded_nelder_mead"}


def gamma_p(shape, argument):
    """Regularized lower incomplete gamma; convergent series / Lentz fraction."""
    if argument <= 0:
        return 0.
    if not math.isfinite(argument):
        return 1.
    factor = math.exp(shape * math.log(argument) - argument - math.lgamma(shape))
    if argument < shape + 1:
        term = total = 1 / shape
        for n in range(1, 10001):
            term *= argument / (shape + n)
            total += term
            if abs(term) < abs(total) * 2e-14:
                return min(1., max(0., total * factor))
    else:
        tiny = 1e-300
        b = argument + 1 - shape
        c, d = 1 / tiny, 1 / b
        fraction = d
        for n in range(1, 10001):
            a = -n * (n - shape)
            b += 2
            d = a * d + b
            if abs(d) < tiny:
                d = tiny
            c = b + a / c
            if abs(c) < tiny:
                c = tiny
            d = 1 / d
            delta = d * c
            fraction *= delta
            if abs(delta - 1) < 2e-14:
                return min(1., max(0., 1 - factor * fraction))
    raise ArithmeticError("incomplete-gamma iteration limit")


def cdf(dist, y):
    family = dist["family"]
    if family == "empirical":
        return sum(v <= y for v in dist["values"]) / len(dist["values"])
    if y <= 0:
        return 0.
    mean, shape = dist["mean"], dist["shape"]
    if family == "lognormal":
        return NORMAL.cdf((math.log(y / mean) + shape * shape / 2) / shape)
    if family == "gamma":
        return gamma_p(shape, y * shape / mean)
    log_power = shape * (math.log(y / mean) + math.lgamma(1 + 1 / shape))
    return 1. if log_power > 7 else -math.expm1(-math.exp(log_power))


def quantile(dist, probability):
    if not 0 < probability < 1:
        raise ValueError("quantile probability must be interior")
    family = dist["family"]
    if family == "empirical":
        values = sorted(dist["values"])
        return values[math.ceil(probability * len(values)) - 1]
    mean, shape = dist["mean"], dist["shape"]
    if family == "lognormal":
        return mean * math.exp(-shape * shape / 2 + shape * NORMAL.inv_cdf(probability))
    if family == "weibull":
        return mean * math.exp(math.log(-math.log1p(-probability)) / shape
                               - math.lgamma(1 + 1 / shape))
    low, high = 0., mean
    for _ in range(100):
        if cdf(dist, high) >= probability:
            break
        high *= 2
    else:
        raise ArithmeticError("gamma quantile bracket failure")
    for _ in range(90):
        mid = (low + high) / 2
        if cdf(dist, mid) < probability:
            low = mid
        else:
            high = mid
    return (low + high) / 2


def pit_interval(dist, y):
    upper = cdf(dist, y)
    lower = (sum(v < y for v in dist["values"]) / len(dist["values"])
             if dist["family"] == "empirical" else upper)
    return [lower, upper]


def nlpd(dist, y):
    if dist["family"] == "empirical":
        return None
    mean, k = dist["mean"], dist["shape"]
    log_y, log_mean = math.log(y), math.log(mean)
    if dist["family"] == "lognormal":
        z = (log_y - log_mean + k * k / 2) / k
        return log_y + math.log(k) + .5 * math.log(2 * math.pi) + z * z / 2
    if dist["family"] == "gamma":
        return (math.lgamma(k) + k * (log_mean - math.log(k))
                - (k - 1) * log_y + y * k / mean)
    log_scale = log_mean - math.lgamma(1 + 1 / k)
    return -math.log(k) + log_scale - (k - 1) * (log_y - log_scale) + math.exp(
        k * (log_y - log_scale))


def crps(dist, y):
    """Exact family formula E|X-y| - E|X-X'|/2, in seconds."""
    if dist["family"] == "empirical":
        values = dist["values"]
        return fmean(abs(v - y) for v in values) - sum(
            abs(v - w) for v in values for w in values) / (2 * len(values) ** 2)
    mean, k = dist["mean"], dist["shape"]
    first = y * (2 * cdf(dist, y) - 1)
    if dist["family"] == "lognormal":
        z = (math.log(y / mean) + k * k / 2) / k
        return first - 2 * mean * (NORMAL.cdf(z - k) + NORMAL.cdf(k / math.sqrt(2)) - 1)
    if dist["family"] == "gamma":
        gini_half = mean * math.exp(math.lgamma(k + .5) - math.lgamma(k + 1)) / math.sqrt(
            math.pi)
        return first - 2 * mean * gamma_p(k + 1, y * k / mean) + mean - gini_half
    power = math.exp(k * (math.log(y / mean) + math.lgamma(1 + 1 / k)))
    return first - 2 * mean * gamma_p(1 + 1 / k, power) + mean * 2 ** (-1 / k)


def fit_model(rows, family, state):
    matrix = [features(row, state) for row in rows]
    ys = [row["S_res_ms"] / 1000 for row in rows]
    names = ["intercept", "x"] + (["C_adm_minus_1"] if state else [])
    base = {"family": family, "state": state, "feature_names": names, "n_train": len(rows)}
    if family == "empirical":
        base["feature_names"] = []
        return dict(base, values=sorted(ys), mean=fmean(ys), median=median(ys),
                    converged=True, boundary_hits=[], method="training_empirical")
    if family == "point":
        return dict(base, beta=least_squares(matrix, ys), converged=True, boundary_hits=[],
                    method="ordinary_least_squares")
    log_ys = [math.log(y) for y in ys]
    beta_log = least_squares(matrix, log_ys)
    sigma = math.sqrt(fmean((y - dot(row, beta_log)) ** 2
                           for row, y in zip(matrix, log_ys, strict=True)))
    sigma = min(2., max(.001, sigma))
    initial_beta = beta_log.copy()
    initial_beta[0] += sigma * sigma / 2
    if family == "lognormal":
        # Unconstrained exact MLE is retained only when inside prespecified box.
        hits = [i for i, b in enumerate(initial_beta) if not -8 < b < 8]
        if sigma in (.001, 2.):
            hits.append(len(initial_beta))
        objective = fmean(nlpd({"family": family, "mean": math.exp(dot(row, initial_beta)),
                               "shape": sigma}, y)
                          for row, y in zip(matrix, ys, strict=True))
        return dict(base, beta=initial_beta, shape=sigma, converged=not hits,
                    boundary_hits=hits, method="closed_form_log_OLS_MLE", iterations=0,
                    objective=objective, initial_parameters=initial_beta + [math.log(sigma)])
    initial_shape = 1 / sigma ** 2 if family == "gamma" else 1.28254983 / sigma
    initial = initial_beta + [math.log(min(10000., max(.05, initial_shape)))]

    def objective(parameters):
        shape = math.exp(parameters[-1])
        return fmean(nlpd({"family": family, "mean": math.exp(dot(row, parameters[:-1])),
                           "shape": shape}, y) for row, y in zip(matrix, ys, strict=True))

    result = minimize(objective, initial, [(-8., 8.)] * len(initial_beta)
                      + [(math.log(.05), math.log(10000.))])
    parameters = result.pop("parameters")
    return dict(base, **result, beta=parameters[:-1], shape=math.exp(parameters[-1]),
                initial_parameters=initial)
