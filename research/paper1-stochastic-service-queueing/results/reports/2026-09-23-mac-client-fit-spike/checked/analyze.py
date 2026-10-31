"""Exploratory scratch analysis, NOT a production model or main-study validator.

Frozen before model scores: training seed29, grouped 5-fold selection on seed29,
primary evaluation seed47, separate sensitivity seed11. Related prompt variants
across all input lengths/caps share a fold. Choose simplest candidate within 5%
of best development RMSE. Never select using seed47/11 scores.
"""

import hashlib
import json
from pathlib import Path
from statistics import NormalDist

import numpy as np

HERE = Path(__file__).parent
data = json.loads((HERE / "evidence.json").read_text())
rows = data["rows"]
train = [r for r in rows if r["seed"] == 29]
test = [r for r in rows if r["seed"] == 47]
sensitivity = [r for r in rows if r["seed"] == 11]
NORM = NormalDist()


def design(rs, name, mode):
    x = np.array([r["lin"] / 1000 for r in rs])
    n = np.array([r["n"] / 100 for r in rs])
    m = np.array([r["cap"] / 100 for r in rs])
    ones = np.ones(len(rs))
    if name == "constant":
        return ones[:, None]
    if name == "power":
        columns = [ones, np.log(x), np.log(m)]
        if mode == "actual_output_diagnostic":
            columns.insert(2, np.log(n))
    else:
        columns = [ones, x, m]
        if mode == "actual_output_diagnostic":
            columns.insert(2, n)
        if name == "interaction":
            columns.append(x * (n if mode == "actual_output_diagnostic" else m))
    return np.column_stack(columns)


def fit(rs, name, mode):
    X = design(rs, name, mode)
    y = np.array([r["y_s"] for r in rs])
    target = np.log(y) if name == "power" else y
    beta, _, rank, singular = np.linalg.lstsq(X, target, rcond=None)
    assert rank == X.shape[1]
    smear = float(np.mean(np.exp(target - X @ beta))) if name == "power" else 1.0
    return {
        "name": name,
        "mode": mode,
        "beta": beta.tolist(),
        "smear": smear,
        "rank": int(rank),
        "condition": float(singular[0] / singular[-1]),
    }


def predict(rs, model):
    z = design(rs, model["name"], model["mode"]) @ np.array(model["beta"])
    return np.exp(z) * model["smear"] if model["name"] == "power" else z


def metrics(rs, pred):
    y = np.array([r["y_s"] for r in rs])
    e = pred - y
    return {
        "n": len(rs),
        "mean_observed_s": float(y.mean()),
        "mean_predicted_s": float(pred.mean()),
        "mae_s": float(abs(e).mean()),
        "rmse_s": float(np.sqrt(np.mean(e**2))),
        "mape_pct": float(100 * np.mean(abs(e) / y)),
        "median_ape_pct": float(100 * np.median(abs(e) / y)),
        "bias_s": float(e.mean()),
        "r2": float(1 - np.sum(e**2) / np.sum((y - y.mean()) ** 2)),
        "nonpositive_predictions": int(np.sum(pred <= 0)),
    }


def fold(r):
    return (r["variant"] % 10) // 2


def cv(rs, name, mode):
    out = np.full(len(rs), np.nan)
    for k in range(5):
        development = [r for r in rs if fold(r) != k]
        indexes = [i for i, r in enumerate(rs) if fold(r) == k]
        held = [rs[i] for i in indexes]
        assert {r["prompt_hash"] for r in development}.isdisjoint(r["prompt_hash"] for r in held)
        assert {r["variant"] for r in development}.isdisjoint(r["variant"] for r in held)
        out[indexes] = predict(held, fit(development, name, mode))
    assert np.isfinite(out).all()
    return out


# Numeric self-check: exactly recover a known synthetic linear relationship.
fake = [
    {**r, "y_s": 0.3 + 2 * r["lin"] / 1000 + 1.7 * r["n"] / 100 + 0.02 * r["cap"] / 100}
    for r in train
]
assert (
    np.max(
        abs(
            predict(fake, fit(fake, "additive", "actual_output_diagnostic"))
            - np.array([r["y_s"] for r in fake])
        )
    )
    < 1e-10
)

result = {
    "scope": "EXPLORATORY_CLIENT_LATENCY_ONLY",
    "split": "fit/select seed29; evaluate seed47; seed11 separate power-confounded sensitivity",
    "selection": "fewest coefficients within 5 percent of minimum grouped-CV RMSE; fixed order breaks ties",
    "units": "seconds; x=Lin/1000; n=Nactual/100; m=Mcap/100",
    "provenance": data["provenance"],
    "overlap": {},
    "modes": {},
}
for seed, rs in [(47, test), (11, sensitivity)]:
    overlap = {r["prompt_hash"] for r in train} & {r["prompt_hash"] for r in rs}
    result["overlap"][str(seed)] = len(overlap)
    assert not overlap

for mode in ["actual_output_diagnostic", "pre_generation_cap_baseline"]:
    names = ["constant", "additive", "interaction", "power"]
    oof = {name: cv(train, name, mode) for name in names}
    scores = {name: metrics(train, oof[name]) for name in names}
    best = min(scores[n]["rmse_s"] for n in names)
    eligible = [
        n
        for n in names
        if scores[n]["rmse_s"] <= 1.05 * best and scores[n]["nonpositive_predictions"] == 0
    ]
    selected = min(eligible, key=lambda n: (design(train, n, mode).shape[1], names.index(n)))
    # Selection is finished before any test scores are computed.
    candidates = {}
    for name in names:
        model = fit(train, name, mode)
        candidates[name] = {
            "model": model,
            "development_cv": scores[name],
            "evaluation47": metrics(test, predict(test, model)),
            "sensitivity11": metrics(sensitivity, predict(sensitivity, model)),
        }
    model = candidates[selected]["model"]
    pred = predict(test, model)
    log_res = np.log(np.array([r["y_s"] for r in train]) / oof[selected])
    mu, sigma = float(log_res.mean()), float(log_res.std(ddof=1))
    y = np.array([r["y_s"] for r in test])
    pit = np.array([NORM.cdf(float(v)) for v in (np.log(y / pred) - mu) / sigma])
    interval = {}
    for coverage in [0.5, 0.8, 0.9, 0.95]:
        z = NORM.inv_cdf((1 + coverage) / 2)
        lo = pred * np.exp(mu - z * sigma)
        hi = pred * np.exp(mu + z * sigma)
        interval[str(coverage)] = {
            "observed_coverage": float(np.mean((y >= lo) & (y <= hi))),
            "mean_width_s": float(np.mean(hi - lo)),
        }
    cells = []
    for lin in [64, 256, 1024, 4096]:
        for cap in [32, 128, 512]:
            idx = [i for i, r in enumerate(test) if r["lin"] == lin and r["cap"] == cap]
            cells.append(dict(lin=lin, cap=cap, **metrics([test[i] for i in idx], pred[idx])))
    drift = []
    for block in range(4):
        idx = [i for i, r in enumerate(test) if block * 60 <= r["order"] < (block + 1) * 60]
        drift.append(dict(block=block, **metrics([test[i] for i in idx], pred[idx])))
    actual_logres = np.log(y / pred)
    residual_corr = {
        key: float(np.corrcoef(actual_logres, [r[key] for r in test])[0, 1])
        for key in ["lin", "n", "cap", "order"]
    }
    result["modes"][mode] = {
        "selected": selected,
        "candidates": candidates,
        "trial_distribution": {
            "kind": "multiplicative lognormal residual from development OOF; unvalidated approximation",
            "mu": mu,
            "sigma": sigma,
            "evaluation47_intervals": interval,
            "evaluation47_pit_mean": float(pit.mean()),
            "evaluation47_pit_deciles": np.histogram(pit, bins=np.linspace(0, 1, 11))[0].tolist(),
            "evaluation47_log_residual_correlation": residual_corr,
        },
        "cells47": cells,
        "timeblocks47": drift,
    }

result["analysis_script_sha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
with (HERE / "results.json").open("x") as f:
    json.dump(result, f, indent=2, allow_nan=False)
for mode, info in result["modes"].items():
    print(mode, "SELECTED", info["selected"])
    for name, c in info["candidates"].items():
        print(
            name,
            "CV_RMSE",
            round(c["development_cv"]["rmse_s"], 4),
            "eval47",
            c["evaluation47"],
            "beta",
            c["model"]["beta"],
        )
    print("distribution", info["trial_distribution"])
    print("sensitivity11", info["candidates"][info["selected"]]["sensitivity11"])
print("selfcheck linear recovery PASS; grouped split PASS; no exact prompt hash overlap PASS")
