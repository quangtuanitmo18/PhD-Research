"""Independent stdlib recalculation of reported selected-model results."""

import hashlib
import json
import math
from pathlib import Path
from statistics import NormalDist

root = Path(__file__).parent
evidence = json.loads((root / "evidence.json").read_text())
results = json.loads((root / "results.json").read_text())
assert (
    hashlib.sha256((root / "analyze.py").read_bytes()).hexdigest()
    == results["analysis_script_sha256"]
)
for provenance in results["provenance"].values():
    for name, digest in provenance["checksums"].items():
        assert hashlib.sha256((Path(provenance["raw"]) / name).read_bytes()).hexdigest() == digest

for mode, info in results["modes"].items():
    selected = info["selected"]
    assert selected == "additive"
    candidate = info["candidates"][selected]
    beta = candidate["model"]["beta"]

    def features(r, mode=mode):
        if mode == "actual_output_diagnostic":
            return [1, r["lin"] / 1000, r["n"] / 100, r["cap"] / 100]
        return [1, r["lin"] / 1000, r["cap"] / 100]

    def predict(r, beta=beta, features=features):
        return sum(a * b for a, b in zip(beta, features(r), strict=True))

    training = [r for r in evidence["rows"] if r["seed"] == 29]
    # OLS normal equations checked independently of NumPy solver.
    for j in range(len(beta)):
        assert abs(sum((predict(r) - r["y_s"]) * features(r)[j] for r in training)) < 1e-8
    for seed, key in [(47, "evaluation47"), (11, "sensitivity11")]:
        rows = [r for r in evidence["rows"] if r["seed"] == seed]
        errors = [predict(r) - r["y_s"] for r in rows]
        actual = {
            "mae_s": sum(abs(v) for v in errors) / len(rows),
            "rmse_s": math.sqrt(sum(v * v for v in errors) / len(rows)),
            "mape_pct": 100
            * sum(abs(v) / r["y_s"] for v, r in zip(errors, rows, strict=True))
            / len(rows),
            "bias_s": sum(errors) / len(rows),
        }
        for k, v in actual.items():
            assert math.isclose(v, candidate[key][k], rel_tol=1e-10, abs_tol=1e-10)
    dist = info["trial_distribution"]
    rows = [r for r in evidence["rows"] if r["seed"] == 47]
    for nominal, values in dist["evaluation47_intervals"].items():
        z = NormalDist().inv_cdf((1 + float(nominal)) / 2)
        count = sum(
            predict(r) * math.exp(dist["mu"] - z * dist["sigma"])
            <= r["y_s"]
            <= predict(r) * math.exp(dist["mu"] + z * dist["sigma"])
            for r in rows
        )
        assert math.isclose(count / len(rows), values["observed_coverage"])
    print(mode, "OLS normal equations, independent error metrics, interval coverage: PASS")
print("30/30 source hashes unchanged; script provenance: PASS")
